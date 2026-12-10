import { EventEmitter } from "node:events";
import net from "node:net";
import { expect, it, vi } from "vitest";
import { CypherStore, FalkorDBStore, StoreError, TransientError } from "../src/index.js";

const client = vi.hoisted(() => {
  const { EventEmitter: Emitter } = require("node:events") as typeof import("node:events");
  const state = { failure: new Error("Socket closed unexpectedly"), isReady: true };
  return Object.assign(new Emitter(), {
    state,
    close: async () => undefined,
    connection: Promise.resolve(state),
    selectGraph: () => ({ query: () => Promise.reject(state.failure) }),
  });
});

vi.mock("falkordb", () => ({ FalkorDB: { connect: async () => client } }));

it("keeps the process up and reports a retryable error when an open FalkorDB connection drops", async () => {
  expect(client).toBeInstanceOf(EventEmitter);
  const store = new FalkorDBStore("127.0.0.1", 6379);
  const exc = await store.runCypher("RETURN 1").catch((e: unknown) => e);
  expect(() => client.emit("error", new Error("Socket closed unexpectedly"))).not.toThrow();
  expect(exc).toBeInstanceOf(TransientError);
  expect([(exc as TransientError).code, (exc as TransientError).retryable, (exc as TransientError).message]).toEqual([
    "connection_lost",
    true,
    "lost the connection to FalkorDB at 127.0.0.1:6379: Socket closed unexpectedly",
  ]);
  await store.close();
});

it("reports a server that refuses or closes a new connection as unreachable, not as a dropped one", async () => {
  const store = new FalkorDBStore("127.0.0.1", 6379);
  await store.runCypher("RETURN 1").catch(() => undefined);
  Object.assign(client.state, { failure: new Error(""), isReady: false });
  client.emit("error", Object.assign(new Error("connect ECONNREFUSED 127.0.0.1:6379"), { code: "ECONNREFUSED" }));
  const exc = await store.runCypher("RETURN 1").catch((e: unknown) => e);
  Object.assign(client.state, { failure: new Error("Socket closed unexpectedly"), isReady: true });
  expect(exc).toBeInstanceOf(StoreError);
  expect([(exc as StoreError).code, (exc as StoreError).retryable, (exc as StoreError).message]).toEqual([
    "store_unreachable",
    false,
    "failed connecting to FalkorDB at 127.0.0.1:6379: connection refused",
  ]);
  await store.close();
  const server = net.createServer((socket) => socket.destroy());
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as net.AddressInfo;
  const bolt = new CypherStore(`bolt://127.0.0.1:${port}`, { auth: ["neo4j", "x"] });
  try {
    const closed = await bolt.runCypher("RETURN 1").catch((e: unknown) => e);
    expect(closed).toBeInstanceOf(StoreError);
    expect([
      (closed as StoreError).constructor.name,
      (closed as StoreError).code,
      (closed as StoreError).retryable,
    ]).toEqual(["StoreError", "store_unreachable", false]);
  } finally {
    await bolt.close();
    server.close();
  }
});
