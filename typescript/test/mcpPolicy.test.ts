import { randomUUID } from "node:crypto";
import { afterAll, describe, expect, it } from "vitest";

import { DEFAULT_SETTINGS } from "../src/index.js";
import { buildServer, close, configure } from "../src/mcp.js";
import { tempKuzu } from "./helpers.js";

const uri = tempKuzu("selfgraph-mcp-policy-");
const SCHEMA = { entities: [{ name: "Person" }, { name: "Company" }], relations: [{ type: "WORKS_AT" }] };
const ROGUE = { entities: [{ id: "weapon:x", name: "X", type: "Weapon" }] };
const PEOPLE = [
  { id: "person:ann", name: "Ann", type: "Person" },
  { id: "company:acme", name: "Acme", type: "Company" },
];
const WORKS_AT = { from_entity: "person:ann", type: "WORKS_AT", to_entity: "company:acme" };
const SIGNED = { by: "security-team", at: "2024-01-01T00:00:00Z" };
const CERTIFIED = { entities: PEOPLE, relations: [{ ...WORKS_AT, certifications: [SIGNED] }] };
const REPLACE = { text: "x", source_id: "doc2", replace_source: true, facts: { entities: [] } };
const needs = (needed: string, profile: string) =>
  `, so it needs the ${needed} tool profile or larger; this server serves the ${profile} profile`;

afterAll(close);

/**
 * Connect an in-memory MCP client to a strict-schema server with the given tool profile, in a fresh namespace.
 *
 * @param tools (string | null): the tools setting.
 * @return (Promise<{ call: (name: string, args: Record<string, unknown>) => Promise<[boolean, Record<string, unknown>]>; destructive: () => Promise<Record<string, unknown>>; close: () => Promise<void> }>): the client helpers.
 */
async function connect(tools: string | null) {
  const namespace = `policy-${randomUUID().slice(0, 12)}`;
  await configure({ ...DEFAULT_SETTINGS, store: "kuzu", uri, namespace, tools, schema: SCHEMA, schema_mode: "strict" });
  const { Client } = await import("@modelcontextprotocol/sdk/client/index.js");
  const { InMemoryTransport } = await import("@modelcontextprotocol/sdk/inMemory.js");
  const server = await buildServer();
  const client = new Client({ name: "test", version: "0" });
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair();
  await server.connect(serverSide);
  await client.connect(clientSide);
  return {
    call: async (name: string, args: Record<string, unknown>): Promise<[boolean, Record<string, unknown>]> => {
      const res = await client.callTool({ name, arguments: args });
      return [res.isError === true, res.structuredContent as Record<string, unknown>];
    },
    destructive: async () =>
      Object.fromEntries((await client.listTools()).tools.map((t) => [t.name, t.annotations?.destructiveHint])),
    close: () => client.close(),
  };
}

describe("MCP write policy", () => {
  it("refuses arguments that loosen the server's policy in the core profile", async () => {
    const refused: [string, Record<string, unknown>, string, string][] = [
      [
        "insert_facts",
        { facts: ROGUE, schema_mode: "off" },
        "schema_mode",
        "schema_mode 'off' is looser than the server's 'strict'",
      ],
      [
        "insert_facts",
        { facts: ROGUE, schema: { entities: [{ name: "Weapon" }] } },
        "schema",
        "schema would replace the server's schema",
      ],
      ["insert_facts", { facts: CERTIFIED, event_time: "garbage" }, "facts", "facts.relations[0] lists certifications"],
      [
        "insert_text",
        { text: "Ann works at Acme.", facts: CERTIFIED },
        "facts",
        "facts.relations[0] lists certifications",
      ],
      ["insert_text", REPLACE, "replace_source", "replace_source can retire facts other writers stated"],
    ];
    const client = await connect(null);
    try {
      for (const [name, args, field, reason] of refused) {
        const [isError, body] = await client.call(name, args);
        expect(isError).toBe(true);
        expect(body).toMatchObject({ code: "profile_required", field });
        expect(body.error).toBe(reason + needs(field === "replace_source" ? "write" : "admin", "core"));
      }
      expect((await client.call("insert_facts", { facts: { entities: PEOPLE }, schema_mode: "strict" }))[0]).toBe(
        false,
      );
      expect((await client.destructive()).insert_text).toBe(false);
    } finally {
      await client.close();
    }
  });

  it("allows what larger profiles cover and rejects a future certification", async () => {
    const write = await connect("write");
    try {
      expect((await write.destructive()).insert_text).toBe(true);
      expect((await write.call("insert_text", REPLACE))[0]).toBe(false);
      const [isError, body] = await write.call("insert_facts", { facts: CERTIFIED });
      expect([isError, body.error]).toEqual([
        true,
        `facts.relations[0] lists certifications${needs("admin", "write")}`,
      ]);
    } finally {
      await write.close();
    }
    const admin = await connect("admin");
    try {
      expect((await admin.call("insert_facts", { facts: ROGUE, schema_mode: "off" }))[0]).toBe(false);
      expect((await admin.call("insert_facts", { facts: CERTIFIED }))[0]).toBe(false);
      const future = {
        ...CERTIFIED,
        relations: [{ ...WORKS_AT, certifications: [{ ...SIGNED, at: "2999-01-01T00:00:00Z" }] }],
      };
      const [isError, body] = await admin.call("insert_facts", { facts: future });
      expect([isError, body.code]).toEqual([true, "invalid_argument"]);
      expect(body.error).toContain("certification at must not be in the future");
    } finally {
      await admin.close();
    }
  });
});
