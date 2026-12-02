import { expect, it, vi } from "vitest";

import { main } from "../src/cli.js";
import { decisionId, preferenceId, relationId } from "../src/ids.js";
import { ConflictError, type SelfGraph } from "../src/index.js";
import { ANN_AT_ACME, forEachStore, freshGraphs, SINGLE_EMPLOYER, tempKuzu, worksAt } from "./helpers.js";

async function staffed(g: SelfGraph): Promise<string> {
  await g.insert.facts({ entities: ANN_AT_ACME.entities });
  await g.entities.create("Initech", "Startup");
  const first = await g.relations.create("person:ann", "WORKS_AT", "company:acme", { evidence: [{ source_id: "s1" }] });
  await g.relations.update(first.id, { set_properties: { role: "dev" } });
  await g.relations.create("person:ann", "WORKS_AT", "startup:initech");
  await g.relations.create("company:globex", "OWNS", "company:acme", { id: "relation:own" });
  await g.preferences.create("person:ann", "employer", "company:globex", { about_entity: "company:acme" });
  await g.decisions.create("Join", {
    steps: [first.id],
    actor_entity: "company:acme",
    alternative_entities: ["company:globex"],
  });
  await g.insert.facts({ relations: [worksAt("person:bob", "company:hooli")] }, { placeholders: true });
  await g.entities.create("Acme Corp", "Company", { id: "company:acme-corp" });
  await g.entities.merge("company:acme", "company:acme-corp");
  return first.id;
}

await forEachStore("maintenance.renameType", (spec) => {
  const open = freshGraphs(spec, "rename");

  it("renames a relation type with its versions, evidence, steps, and retirements", async () => {
    const g = open({ schema: SINGLE_EMPLOYER, contradiction: "supersede" });
    await g.insert.facts({ entities: ANN_AT_ACME.entities });
    const first = await g.relations.create("person:ann", "WORKS_AT", "company:acme", {
      evidence: [{ source_id: "s1" }],
    });
    await g.relations.update(first.id, { set_properties: { role: "dev" } });
    await g.relations.create("person:ann", "WORKS_AT", "company:globex");
    await g.decisions.create("Join", { steps: [first.id] });
    const plan = await g.maintenance.renameType("works at", "employed_by", { kind: "relation" });
    expect(plan).toMatchObject({ old: "WORKS_AT", new: "EMPLOYED_BY", entities: 0, relations: 2, decisions: 1 });
    expect(plan.warnings.map((w) => w.code)).toEqual(["unknown_relation_type"]);
    await g.maintenance.renameType("WORKS_AT", "EMPLOYED_BY", { kind: "relation", dry_run: false });
    expect(await g.relations.get(first.id)).toBeNull();
    const moved = relationId("person:ann", "EMPLOYED_BY", "company:acme");
    const versions = await g.relations.versions(moved, { newest_first: false });
    expect(versions.map((v) => [v.type, v.revision, v.properties])).toEqual([
      ["EMPLOYED_BY", 1, {}],
      ["EMPLOYED_BY", 2, { role: "dev" }],
    ]);
    expect(versions[1]!.invalidated_by).toBe(relationId("person:ann", "EMPLOYED_BY", "company:globex"));
    expect((await g.relations.evidence(moved)).items.map((e) => e.source_id)).toEqual(["s1"]);
    expect((await g.decisions.list()).items[0]!.steps.map((s) => s.relation_id)).toEqual([moved]);
    await g.relations.create("person:ann", "LIKES", "company:acme");
    await g.relations.create("person:ann", "ENJOYS", "company:acme");
    const taken = relationId("person:ann", "ENJOYS", "company:acme");
    expect((await g.maintenance.renameType("likes", "enjoys", { kind: "relation" })).conflicts).toEqual([taken]);
    const apply = g.maintenance.renameType("LIKES", "ENJOYS", { kind: "relation", dry_run: false });
    await expect(apply).rejects.toThrow(ConflictError);
    await expect(g.maintenance.renameType("LIKES", "prefers", { kind: "relation" })).rejects.toThrow(/reserved/);
    await expect(g.maintenance.renameType("LIKES", "X", { kind: "edge" as never })).rejects.toThrow(/kind must be/);
  });

  it("moves ids, every relation version, and what references them", async () => {
    const g = open({ schema: SINGLE_EMPLOYER, contradiction: "supersede" });
    const first = await staffed(g);
    const plan = await g.maintenance.renameType("company", "Employer");
    const counts = (r: typeof plan) => [r.dry_run, r.entities, r.relations, r.preferences, r.decisions, r.conflicts];
    expect(counts(plan)).toEqual([true, 3, 3, 1, 1, []]);
    expect(plan.warnings.map((w) => w.code)).toEqual(["unknown_entity_type"]);
    expect(counts(await g.maintenance.renameType("company", "Employer", { dry_run: false }))).toEqual([
      false,
      3,
      3,
      1,
      1,
      [],
    ]);
    expect(await g.entities.get("company:acme")).toBeNull();
    expect(await g.relations.get(first)).toBeNull();
    expect(await g.entities.get("employer:acme")).toMatchObject({ type: "Employer", name: "Acme" });
    expect(await g.entities.get("employer:hooli")).toMatchObject({ placeholder: true });
    const moved = relationId("person:ann", "WORKS_AT", "employer:acme");
    const versions = await g.relations.versions(moved, { newest_first: false });
    expect(versions.map((v) => [v.revision, v.properties])).toEqual([
      [1, {}],
      [2, { role: "dev" }],
    ]);
    expect(versions[1]!.invalidated_by).toBe(relationId("person:ann", "WORKS_AT", "startup:initech"));
    expect((await g.relations.evidence(moved)).items.map((e) => e.source_id)).toEqual(["s1"]);
    expect(await g.relations.get("relation:own")).toMatchObject({
      from_entity: "employer:globex",
      to_entity: "employer:acme",
    });
    const [pref] = (await g.preferences.list("person:ann")).items;
    expect(pref).toMatchObject({
      id: preferenceId("person:ann", "preference", "employer", "employer:globex"),
      value_entity: "employer:globex",
      about_entity: "employer:acme",
    });
    const trace = await g.decisions.get(decisionId("employer:acme", "Join"));
    expect(trace).toMatchObject({
      alternative_entities: ["employer:globex"],
      steps: [{ relation_id: moved, to_entity: "employer:acme" }],
    });
    expect((await g.entities.merges("employer:acme")).items.map((m) => m.survivor_id)).toEqual(["employer:acme"]);
    expect((await g.maintenance.renameType("company", "Employer", { dry_run: false })).entities).toBe(0);
  });

  it("refuses conflicts, reserved and undeclared types, and keeps ids on a case change", async () => {
    const g = open({ schema: { entities: [{ name: "Person" }, { name: "Firm", aliases: ["Biz"] }] } });
    await g.entities.create("Acme", "Company");
    await g.entities.create("Acme", "Firm");
    expect(await g.maintenance.renameType("Company", "biz")).toMatchObject({
      new: "Firm",
      conflicts: ["firm:acme"],
      warnings: [],
    });
    await expect(g.maintenance.renameType("Company", "Firm", { dry_run: false })).rejects.toThrow(ConflictError);
    expect(await g.entities.get("company:acme")).toMatchObject({ type: "Company" });
    await expect(g.maintenance.renameType("Company", "Relation")).rejects.toThrow(/reserved/);
    const strict = open({ schema: { entities: [{ name: "Person" }] }, schema_mode: "strict" });
    await expect(strict.maintenance.renameType("person", "Human")).rejects.toMatchObject({ code: "schema_violation" });
  });
});

it("renames a type on the CLI", async () => {
  const flags = ["--store", "kuzu", "--uri", tempKuzu("sg-rename-"), "--namespace", "rename"];
  const out: string[] = [];
  const write = vi.spyOn(process.stdout, "write").mockImplementation((chunk: unknown, ...rest: unknown[]) => {
    out.push(String(chunk));
    (rest.find((r) => typeof r === "function") as (() => void) | undefined)?.();
    return true;
  });
  try {
    expect(await main([...flags, "entity", "create", "--name", "Ann", "--type", "person"])).toBe(0);
    out.length = 0;
    expect(await main([...flags, "maintenance", "rename-type", "person", "Person", "--apply"])).toBe(0);
  } finally {
    write.mockRestore();
  }
  expect(JSON.parse(out.join(""))).toMatchObject({ dry_run: false, entities: 1, relations: 0, new: "Person" });
});
