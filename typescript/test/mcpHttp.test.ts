import { request } from "node:http";
import { createServer } from "node:net";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ValidationError } from "../src/errors.js";
import { DEFAULT_SETTINGS } from "../src/index.js";
import { runHttp } from "../src/mcp.js";
import { tempKuzu } from "./helpers.js";

const FACTS = {
  entities: [
    { name: "Ann", type: "Person" },
    { name: "Acme", type: "Company" },
  ],
  relations: [{ from_entity: "person:ann", type: "WORKS_AT", to_entity: "company:acme" }],
};
const settings = { ...DEFAULT_SETTINGS, store: "kuzu", uri: tempKuzu("selfgraph-mcp-http-") };

afterEach(() => {
  vi.unstubAllEnvs();
});

/**
 * Ask the OS for a port nothing listens on.
 *
 * @return (Promise<number>): the port.
 */
function freePort(): Promise<number> {
  return new Promise((resolve) => {
    const probe = createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address() as { port: number };
      probe.close(() => resolve(port));
    });
  });
}

/**
 * POST an empty JSON body and return the status and body, whatever the status.
 *
 * @param url (string): the endpoint.
 * @param headers (Record<string, string>): extra request headers.
 * @return (Promise<[number, string]>): the status and the response text.
 */
function post(url: string, headers: Record<string, string>): Promise<[number, string]> {
  return new Promise((resolve, reject) => {
    const req = request(url, { method: "POST", headers: { "content-type": "application/json", ...headers } }, (res) => {
      let body = "";
      res.on("data", (chunk) => {
        body += chunk;
      });
      res.on("end", () => resolve([res.statusCode ?? 0, body]));
    });
    req.on("error", reject);
    req.end("{}");
  });
}

/**
 * Open one MCP session over HTTP with the bearer token and call tools in order.
 *
 * @param url (string): the endpoint.
 * @param calls ([string, Record<string, unknown>][]): the tool names and arguments.
 * @return (Promise<Record<string, unknown>[]>): each call's structured content.
 */
async function sessionCalls(url: string, calls: [string, Record<string, unknown>][]) {
  const client = new Client({ name: "test", version: "0" });
  const headers = { Authorization: "Bearer s3cret" };
  await client.connect(new StreamableHTTPClientTransport(new URL(url), { requestInit: { headers } }));
  const out: Record<string, unknown>[] = [];
  for (const [name, args] of calls) {
    out.push((await client.callTool({ name, arguments: args })).structuredContent as Record<string, unknown>);
  }
  await client.close();
  return out;
}

describe("MCP over HTTP", () => {
  it("needs the token and a loopback host, and keeps hints and evidence per session", async () => {
    vi.stubEnv("SELFGRAPH_MCP_TOKEN", "s3cret");
    const server = await runHttp(settings, { port: await freePort() });
    try {
      expect(await post(server.url, {})).toEqual([401, '{"error":"a valid bearer token is required"}']);
      expect((await post(server.url, { Authorization: "Bearer wrong" }))[0]).toBe(401);
      expect(await post(server.url, { Host: "evil.example:80" })).toEqual([
        403,
        '{"error":"the Host header must name a loopback address"}',
      ]);
      expect(await post(server.url, { Origin: "http://evil.example" })).toEqual([
        403,
        '{"error":"the Origin header must name a loopback address"}',
      ]);
      const numbered: [string, Record<string, unknown>] = ["retrieve", { query: "Ann", numbered: true }];
      const calls: [string, Record<string, unknown>][] = [
        ["list_namespaces", {}],
        ["nope", {}],
        ["nope", {}],
        ["insert_facts", { facts: FACTS }],
        numbered,
      ];
      const first = await sessionCalls(server.url, [...calls, numbered]);
      const second = await sessionCalls(server.url, [calls[1]!, numbered]);
      expect(first[0]!.active).toBe("default");
      expect(first[1]!.error).toBe("unknown tool 'nope'");
      expect(first[1]).toHaveProperty("hint");
      expect(first[2]).not.toHaveProperty("hint");
      expect(second[0]).toHaveProperty("hint");
      const evidence = (result: Record<string, unknown> | undefined) => result!.evidence as { n: number }[];
      const held = evidence(first[4]).length;
      expect(held).toBeGreaterThan(0);
      expect(evidence(first[5])[0]!.n).toBe(held + 1);
      expect(evidence(second[1])[0]!.n).toBe(1);
    } finally {
      await server.close();
    }
  });

  it.each([
    [
      { host: "0.0.0.0" },
      "token",
      "host '0.0.0.0' is not a loopback address, so the server needs a token; pass --token (or SELFGRAPH_MCP_TOKEN)",
    ],
    [{ port: "http" }, "port", "port must be an integer from 1 to 65535, got 'http'"],
    [{ port: 70000 }, "port", "port must be an integer from 1 to 65535, got 70000"],
  ])("refuses bad options before serving: %o", async (options, field, message) => {
    vi.stubEnv("SELFGRAPH_MCP_TOKEN", "");
    const error = await runHttp(settings, options).catch((exc: unknown) => exc);
    expect(error).toBeInstanceOf(ValidationError);
    expect([(error as ValidationError).code, (error as ValidationError).field]).toEqual(["invalid_setting", field]);
    expect((error as ValidationError).message.split("\n")[0]).toBe(message);
  });
});
