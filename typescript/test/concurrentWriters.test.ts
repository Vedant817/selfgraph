import { expect, it } from "vitest";
import type { Entity, EntityResolver, ResolutionDecision, SelfGraph } from "../src/index.js";
import { DefaultResolver } from "../src/index.js";
import type { ParsedEntityInput } from "../src/models.js";
import { forEachStore, freshGraphs } from "./helpers.js";

/**
 * Two resolvers that each wait a moment for the other writer before resolving, so both read before either writes.
 *
 * @return ([EntityResolver, EntityResolver]): one resolver per writer.
 */
function meeting(): [EntityResolver, EntityResolver] {
  const arrived = [false, false];
  const wake: (() => void)[] = [];
  const met = [new Promise<void>((r) => wake.push(r)), new Promise<void>((r) => wake.push(r))];
  const make = (self: number): EntityResolver => ({
    within_batch: false,
    async resolve(candidate: ParsedEntityInput, existing: readonly Entity[]): Promise<ResolutionDecision> {
      if (!arrived[self]) {
        arrived[self] = true;
        wake[self]!();
        await Promise.race([met[1 - self], new Promise((r) => setTimeout(r, 1000))]);
      }
      return new DefaultResolver().resolve(candidate, existing);
    },
  });
  return [make(0), make(1)];
}

const onCall = (who: string) => ({
  entities: [
    { type: "Person", name: who },
    { type: "Team", name: "Payments" },
  ],
  relations: [{ from_entity: `person:${who.toLowerCase()}`, type: "ON_CALL_FOR", to_entity: "team:payments" }],
});

await forEachStore("concurrent writers", (spec) => {
  const fresh = freshGraphs(spec, "writers");
  const server = spec.name === "neo4j" || spec.name === "memgraph";

  const write = (g: SelfGraph, who: string, resolver: EntityResolver | null = null) =>
    g.insert.text(`${who} is on call.`, { source_id: "oncall.md", replace_source: true, facts: onCall(who), resolver });
  const onCallNow = async (g: SelfGraph) =>
    (await g.relations.list({ to_entity: "team:payments" })).items.map((r) => r.from_entity).sort();

  it.runIf(server)("leaves one version current after concurrent replace_source writes", async () => {
    const g = fresh();
    await write(g, "Zed");
    const [a, b] = meeting();
    await Promise.all([write(g, "Ann", a), write(g, "Bob", b)]);
    expect(await onCallNow(g)).toHaveLength(1);
    await write(g, "Cat");
    expect(await onCallNow(g)).toEqual(["person:cat"]);
  });

  it.runIf(spec.name === "neo4j")("resolves a concurrent alias and name into one entity", async () => {
    const g = fresh();
    const [a, b] = meeting();
    await Promise.all([
      g.insert.facts(
        { entities: [{ type: "Company", name: "Northwind Holdings", aliases: ["NWH"] }] },
        { resolver: a },
      ),
      g.insert.facts({ entities: [{ type: "Company", name: "NWH", properties: { hq: "Oslo" } }] }, { resolver: b }),
    ]);
    expect((await g.entities.list()).items.map((e) => e.name)).toHaveLength(1);
  });
});
