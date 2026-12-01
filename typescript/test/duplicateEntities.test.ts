import { join } from "node:path";

import { afterAll, beforeAll, expect, it } from "vitest";

import { DEFAULT_SETTINGS, type DuplicateEntitiesOptions, type SelfGraph, ValidationError } from "../src/index.js";
import { buildServer, callTool, close, configure } from "../src/mcp.js";
import { buildCli, forEachStore, freshGraphs, runCli, type StoreSpec, tempDir, tempKuzu } from "./helpers.js";

const PEOPLE = [
  { type: "Person", name: "Ada Lovelace", external_ids: { crm: "1" } },
  { type: "Person", name: "Augusta King", external_ids: { crm: "1" } },
  { type: "Person", name: "Jonathan Smithers" },
  { type: "Person", name: "Jonathon Smithers" },
];
const FACTS = {
  entities: [
    ...PEOPLE,
    { type: "Company", name: "Initech", external_ids: { crm: "7" } },
    { type: "Company", name: "Initech Systems", aliases: ["Initech"] },
    { type: "Company", name: "Initrode", external_ids: { crm: "7" } },
    { type: "Product", name: "Initech" },
    { type: "Place", name: "New York", aliases: ["NYC"] },
    { type: "Place", name: "Big Apple", aliases: ["nyc"] },
    { type: "Project", name: "Project 12" },
    { type: "Project", name: "Project 13" },
  ],
  relations: [{ from_entity: "person:ada-lovelace", type: "VISITED", to_entity: "place:nyc" }],
};
const INITECH = ["company:initech", "company:initech-systems", "company:initrode"];
const ADA = ["person:ada-lovelace", "person:augusta-king"];
const SMITHERS = ["person:jonathan-smithers", "person:jonathon-smithers"];
const NYC = ["place:big-apple", "place:new-york"];

/**
 * List the duplicate groups as [entities, reason, confidence] with the confidence to four decimals.
 *
 * @param g (SelfGraph): the graph.
 * @param options (DuplicateEntitiesOptions): the finder options.
 * @return (Promise<unknown[]>): the groups.
 */
async function groups(g: SelfGraph, options: DuplicateEntitiesOptions = {}): Promise<unknown[]> {
  const found = await g.maintenance.duplicateEntities(options);
  return found.map((d) => [d.entities, d.reason, Math.round(d.confidence * 1e4) / 1e4]);
}

function suite(spec: StoreSpec) {
  const open = freshGraphs(spec, "dupes");

  it("groups the pairs the default resolver would merge", async () => {
    const g = open({ resolver: "exact" });
    await g.insert.facts(FACTS, { placeholders: true });
    expect((await g.entities.get("place:nyc"))!.placeholder).toBe(true);
    expect(await groups(g)).toEqual([
      [INITECH, "external_id", 1],
      [ADA, "external_id", 1],
      [SMITHERS, "similarity", 0.9765],
      [NYC, "alias", 0.95],
    ]);
    expect(await groups(g, { limit: 1 })).toEqual([[INITECH, "external_id", 1]]);
    expect(await groups(g, { type: "PERSON", threshold: 1 })).toEqual([[ADA, "external_id", 1]]);
    expect(await groups(g, { threshold: 0.5, type: "project" })).toEqual([]);
  });

  it("follows schema type compatibility and feeds entities.merge", async () => {
    const schema = { entities: [{ name: "Org" }, { name: "Company", parent: "Org" }, { name: "Person" }] };
    const g = open({ schema, resolver: "exact" });
    await g.insert.facts({
      entities: [
        { type: "Org", name: "Acme", external_ids: { t: "1" } },
        { type: "Company", name: "Acme Widgets", external_ids: { t: "1" } },
        { type: "Person", name: "Acme", external_ids: { t: "1" } },
      ],
    });
    const pair = [["company:acme-widgets", "org:acme"], "external_id", 1];
    expect(await groups(g)).toEqual([pair]);
    expect(await groups(g, { type: "company" })).toEqual([pair]);
    expect(await groups(g, { type: "Person" })).toEqual([]);
    await g.entities.merge("org:acme", "company:acme-widgets");
    expect(await groups(g)).toEqual([]);
  });

  it.each([
    [{ threshold: 0 }, undefined],
    [{ threshold: 1.5 }, undefined],
    [{ threshold: true as unknown as number }, undefined],
    [{ limit: 0 }, "limit"],
  ])("rejects %j", async (options, field) => {
    const err = await open()
      .maintenance.duplicateEntities(options)
      .catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ValidationError);
    expect((err as { field?: string }).field).toBe(field);
  });
}

await forEachStore("maintenance.duplicateEntities", suite);

const dir = tempDir("sg-dupes-cli-");
const uri = tempKuzu("sg-dupes-mcp-");
beforeAll(buildCli);
afterAll(close);

it("lists duplicate entities from the CLI", () => {
  const kuzu = ["--store", "kuzu", "--uri", join(dir, "cli.kuzu"), "--namespace", "cli_dupes"];
  const env = { SELFGRAPH_STORE: "", SELFGRAPH_URI: undefined };
  const facts = JSON.stringify(FACTS);
  const insert = runCli([...kuzu, "insert", "facts", "-", "--resolver", "exact", "--placeholders"], {
    input: facts,
    env,
  });
  expect(insert.code).toBe(0);
  const args = ["maintenance", "duplicate-entities", "--type", "person", "--threshold", "1", "--limit", "5"];
  expect(runCli([...kuzu, ...args], { env }).out).toEqual([{ entities: ADA, reason: "external_id", confidence: 1 }]);
});

it("serves maintenance_duplicate_entities as a read-only MCP tool", async () => {
  await configure({ ...DEFAULT_SETTINGS, store: "kuzu", uri, namespace: "mcp_dupes" });
  expect((await callTool("insert_facts", { facts: { entities: PEOPLE }, resolver: "exact" })).isError).toBe(false);
  const { result } = await callTool("maintenance_duplicate_entities", { type: "Person", limit: 1 });
  expect(result).toEqual([{ entities: ADA, reason: "external_id", confidence: 1 }]);
  const { Client } = await import("@modelcontextprotocol/sdk/client/index.js");
  const { InMemoryTransport } = await import("@modelcontextprotocol/sdk/inMemory.js");
  const [server, client] = [await buildServer(), new Client({ name: "test", version: "0" })];
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair();
  await server.connect(serverSide);
  await client.connect(clientSide);
  try {
    const tool = (await client.listTools()).tools.find((t) => t.name === "maintenance_duplicate_entities");
    expect(tool!.annotations).toEqual({ readOnlyHint: true });
  } finally {
    await client.close();
  }
});
