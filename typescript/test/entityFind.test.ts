import { expect, it } from "vitest";

import { type EntityMatch, type SelfGraph, type SelfGraphOptions, ValidationError } from "../src/index.js";
import { findEntities } from "../src/resolution.js";
import { forEachStore, freshGraphs, type StoreSpec } from "./helpers.js";

const PEOPLE: Array<[string, string, string[]]> = [
  ["Ann Lee", "Person", ["Ann", "Annie"]],
  ["Ann", "Person", []],
  ["Ann", "Company", []],
  ["Jonathan Smithers", "Person", []],
  ["Project 12", "Project", []],
];

const found = (matches: EntityMatch[]) => matches.map((m) => [m.entity.id, m.score, m.matched]);
const ids = (matches: EntityMatch[]) => matches.map((m) => m.entity.id);

function suite(spec: StoreSpec): void {
  const open = freshGraphs(spec, "find");
  const graph = async (options: SelfGraphOptions = {}): Promise<SelfGraph> => {
    const g = open(options);
    for (const [name, type, aliases] of PEOPLE) await g.entities.create(name, type, { aliases });
    return g;
  };

  it("matches names and aliases ignoring case, ranked by id", async () => {
    const g = await graph();
    expect(found(await g.entities.find("ann"))).toEqual([
      ["company:ann", 1, "name"],
      ["person:ann", 1, "name"],
      ["person:ann-lee", 1, "alias"],
    ]);
    expect(found(await g.entities.find("  ANNIE "))).toEqual([["person:ann-lee", 1, "alias"]]);
    expect(found(await g.entities.find("ann", { limit: 1 }))).toEqual([["company:ann", 1, "name"]]);
    expect(await g.entities.find("Ann Le")).toEqual([]);
  });

  it("filters by type, where a schema alias matches its type", async () => {
    const g = await graph({
      schema: { entities: [{ name: "Person", aliases: ["Human"] }, { name: "Company" }, { name: "Project" }] },
    });
    expect(ids(await g.entities.find("ann", { type: "person" }))).toEqual(["person:ann", "person:ann-lee"]);
    expect(ids(await g.entities.find("ann", { type: "Human" }))).toEqual(["person:ann", "person:ann-lee"]);
    expect(await g.entities.find("ann", { type: "Place" })).toEqual([]);
  });

  it("adds similar names when fuzzy but keeps distinct ones apart", async () => {
    const g = await graph();
    expect(await g.entities.find("Jonathon Smithers")).toEqual([]);
    const [match, ...rest] = await g.entities.find("Jonathon Smithers", { fuzzy: true });
    expect(rest).toEqual([]);
    expect([match!.entity.id, match!.matched]).toEqual(["person:jonathan-smithers", "similarity"]);
    expect(match!.score).toBeGreaterThanOrEqual(0.92);
    expect(match!.score).toBeLessThan(1);
    expect(await g.entities.find("Project 13", { fuzzy: true })).toEqual([]);
    expect(found(await g.entities.find("ann", { fuzzy: true, type: "Company" }))).toEqual([["company:ann", 1, "name"]]);
  });

  it("never returns a deleted entity", async () => {
    const g = await graph();
    await g.entities.create("Gone", "Thing", { aliases: ["Ann"] });
    expect(ids(await g.entities.find("ann"))).toContain("thing:gone");
    await g.entities.delete("thing:gone");
    expect(ids(await g.entities.find("ann"))).not.toContain("thing:gone");
    expect(ids(await g.entities.find("ann", { fuzzy: true }))).not.toContain("thing:gone");
  });

  it("scans for the same matches on a store without a key table", async () => {
    const g = await graph();
    const store = Object.assign(Object.create(g.store), { entitiesMatching: undefined });
    const scanned = await findEntities(store, g.namespace, "ann", { type: null, fuzzy: false, limit: 10 });
    expect(found(scanned)).toEqual(found(await g.entities.find("ann")));
  });

  it("validates its arguments", async () => {
    const g = await graph();
    for (const [call, message] of [
      [() => g.entities.find(" "), "name cannot be empty"],
      [() => g.entities.find(5 as never), "name must be a string, got number"],
      [() => g.entities.find("ann", { limit: 0 }), "limit must be >= 1, got 0"],
      [() => g.entities.find("ann", { fuzzy: "yes" as never }), "fuzzy must be a boolean, got str"],
      [() => g.entities.find("ann", { type: 5 as never }), "type filter must be a string or null"],
      [() => g.entities.find("ann", { depth: 1 } as never), "unknown option 'depth' for entities.find"],
    ] as const) {
      await expect(call()).rejects.toThrow(ValidationError);
      await expect(call()).rejects.toThrow(message);
    }
  });
}

await forEachStore("entities.find", suite);
