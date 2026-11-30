import { expect, it } from "vitest";

import { type NeighborsResult, NotFoundError, type SelfGraph, ValidationError } from "../src/index.js";
import { forEachStore, freshGraphs, type StoreSpec } from "./helpers.js";

const LINKS = ["ab", "ac", "bd", "cd", "de", "fa"];

const NAV_FACTS = {
  entities: [..."abcdef"].map((name) => ({ type: "Thing", name })),
  relations: [
    ...LINKS.map((pair) => ({
      id: `relation:${pair}`,
      from_entity: `thing:${pair[0]}`,
      type: "LINKS",
      to_entity: `thing:${pair[1]}`,
    })),
    { id: "relation:owns", from_entity: "thing:a", type: "OWNS", to_entity: "thing:b" },
  ],
};

const reached = (result: NeighborsResult) => result.neighbors.map((n) => [n.entity.id, n.distance]);

async function instant(): Promise<Date> {
  await new Promise((r) => setTimeout(r, 10));
  const stamp = new Date();
  await new Promise((r) => setTimeout(r, 10));
  return stamp;
}

function suite(spec: StoreSpec): void {
  const open = freshGraphs(spec, "nav");
  const graph = async (options = {}): Promise<SelfGraph> => {
    const g = open(options);
    await g.insert.facts(NAV_FACTS);
    return g;
  };

  it("lists neighbors by depth and direction", async () => {
    const g = await graph();
    const one = await g.neighbors("thing:a");
    expect(one.start.id).toBe("thing:a");
    expect(reached(one)).toEqual([
      ["thing:b", 1],
      ["thing:c", 1],
      ["thing:f", 1],
    ]);
    expect(one.relations.map((r) => r.id)).toEqual(["relation:ab", "relation:ac", "relation:fa", "relation:owns"]);
    expect(one.truncated).toBe(false);
    expect(reached(await g.neighbors("thing:a", { depth: 2, direction: "out" }))).toEqual([
      ["thing:b", 1],
      ["thing:c", 1],
      ["thing:d", 2],
    ]);
    expect(reached(await g.neighbors("thing:d", { depth: 3, direction: "in" }))).toEqual([
      ["thing:b", 1],
      ["thing:c", 1],
      ["thing:a", 2],
      ["thing:f", 3],
    ]);
    expect(reached(await g.neighbors("thing:e", { depth: 4, direction: "out" }))).toEqual([]);
  });

  it("follows only the given relation types", async () => {
    const g = await graph({ schema: { relations: [{ type: "OWNS", aliases: ["HOLDS"] }, { type: "LINKS" }] } });
    const owned = await g.neighbors("thing:a", { depth: 3, types: ["owns"] });
    expect(reached(owned)).toEqual([["thing:b", 1]]);
    expect(owned.relations.map((r) => r.id)).toEqual(["relation:owns"]);
    expect(reached(await g.neighbors("thing:a", { types: ["holds"] }))).toEqual([["thing:b", 1]]);
    expect((await g.neighbors("thing:a", { depth: 3, types: ["Links", "owns"] })).neighbors).toHaveLength(5);
  });

  it("keeps the nearest entities up to limit and reports truncation", async () => {
    const g = await graph();
    const cut = await g.neighbors("thing:a", { depth: 4, limit: 3 });
    expect(reached(cut)).toEqual([
      ["thing:b", 1],
      ["thing:c", 1],
      ["thing:f", 1],
    ]);
    expect(cut.truncated).toBe(true);
    expect(cut.relations.some((r) => r.from_entity === "thing:d" || r.to_entity === "thing:d")).toBe(false);
    const whole = await g.neighbors("thing:a", { depth: 4, limit: 5 });
    expect(whole.neighbors.map((n) => n.entity.id)).toEqual(["thing:b", "thing:c", "thing:f", "thing:d", "thing:e"]);
    expect(whole.truncated).toBe(false);
  });

  it("walks the relations valid at as_of", async () => {
    const g = open({
      schema: {
        entities: [{ name: "Person" }, { name: "Company" }],
        relations: [{ type: "WORKS_AT", from: { types: ["Person"], max_count: 1 } }],
      },
      contradiction: "supersede",
    });
    await g.insert.facts({
      entities: [
        { type: "Person", name: "Ann" },
        { type: "Company", name: "Acme" },
        { type: "Company", name: "Globex" },
      ],
    });
    await g.relations.create("person:ann", "WORKS_AT", "company:acme");
    const before = await instant();
    await g.relations.create("person:ann", "WORKS_AT", "company:globex");
    const after = await instant();
    expect(reached(await g.neighbors("person:ann", { as_of: before }))).toEqual([["company:acme", 1]]);
    expect(reached(await g.neighbors("person:ann", { as_of: after }))).toEqual([["company:globex", 1]]);
    expect(reached(await g.neighbors("person:ann"))).toEqual([["company:globex", 1]]);
    expect(reached(await g.neighbors("person:ann", { known_at: before }))).toEqual([["company:acme", 1]]);
  });

  it("rejects missing entities and never walks through a deleted one", async () => {
    const g = await graph();
    await expect(g.neighbors("thing:zed")).rejects.toThrow(new NotFoundError("Entity", "thing:zed"));
    await g.entities.delete("thing:d");
    expect(reached(await g.neighbors("thing:b", { depth: 4, direction: "out" }))).toEqual([]);
    await expect(g.neighbors("thing:d")).rejects.toThrow(NotFoundError);
  });

  it("validates its arguments", async () => {
    const g = await graph();
    for (const [call, message] of [
      [() => g.neighbors("thing:a", { depth: 0 }), "depth must be between 1 and 4, got 0"],
      [() => g.neighbors("thing:a", { depth: true as never }), "depth must be an integer"],
      [() => g.neighbors("thing:a", { direction: "up" as never }), "direction must be one of out, in, both, got 'up'"],
      [() => g.neighbors("thing:a", { types: "LINKS" as never }), "types must be a list of strings"],
      [() => g.neighbors("thing:a", { types: [] }), "types must name at least one relation type"],
      [() => g.neighbors("thing:a", { limit: 0 }), "limit must be >= 1, got 0"],
      [() => g.neighbors("thing:a", { hops: 2 } as never), "unknown option 'hops' for neighbors"],
      [() => g.neighbors("a"), "entity id must be 'type:name'"],
    ] as const) {
      await expect(call()).rejects.toThrow(ValidationError);
      await expect(call()).rejects.toThrow(message);
    }
  });
}

await forEachStore("neighbors", suite);
