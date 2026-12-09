import { expect, it } from "vitest";

import { StoreError } from "../src/index.js";
import { decodeRelation, decodeTombstone, decodeTrace } from "../src/serde.js";

const created = "2024-01-01T00:00:00Z";
const edge = { from_entity: "person:a", to_entity: "person:b", type: "KNOWS" };

function malformed(fn: () => unknown): StoreError {
  try {
    fn();
  } catch (exc) {
    expect(exc).toBeInstanceOf(StoreError);
    expect(exc).toMatchObject({ code: "invalid_stored_data", field: "doc" });
    return exc as StoreError;
  }
  throw new Error("expected the decoder to reject the stored record");
}

it("rejects an unknown decision status with the stored-data code", () => {
  const props = {
    id: "decision:x",
    ns: "codes",
    title: "t",
    status: "bogus",
    created_at: created,
    updated_at: created,
  };
  const exc = malformed(() => decodeTrace(props, []));
  expect(exc.message).toBe("stored document 'decision:x' in namespace 'codes' is malformed");
});

it("rejects a null certification time", () => {
  const props = {
    id: "relation:x",
    ns: "codes",
    created_at: created,
    certifications_json: JSON.stringify([{ by: "a", at: null, until: null }]),
  };
  const exc = malformed(() => decodeRelation(props, edge));
  expect(exc.message).toContain("'relation:x'");
});

it("rejects an unknown tombstone kind or cause", () => {
  const base = {
    ns: "codes",
    target_id: "person:a",
    kind: "entity",
    type: "Person",
    cause: "delete",
    deleted_at: created,
  };
  malformed(() => decodeTombstone({ ...base, kind: "bogus" }));
  malformed(() => decodeTombstone({ ...base, cause: "bogus" }));
});

it("matches Python numeric coercion for stored counts and relevance", () => {
  expect(decodeRelation({ id: "relation:x", created_at: created, source_count: "2" }, edge).source_count).toBe(2);
  expect(decodeRelation({ id: "relation:x", created_at: created, source_count: true }, edge).source_count).toBe(1);
  malformed(() => decodeRelation({ id: "relation:x", created_at: created, source_count: "1.5" }, edge));
  expect(decodeRelation({ id: "relation:x", created_at: created, relevance: "Infinity" }, edge).relevance).toBe(Infinity);
  expect(decodeRelation({ id: "relation:x", created_at: created, relevance: "nan" }, edge).relevance).toBeNaN();
  malformed(() => decodeRelation({ id: "relation:x", created_at: created, relevance: "abc" }, edge));
});
