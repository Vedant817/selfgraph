import { join } from "node:path";
import { beforeAll, expect, it } from "vitest";

import { ids, type Reranker, type SearchResult, type SelfGraph, type SelfGraphOptions } from "../src/index.js";
import { comparePy } from "../src/internal/py.js";
import { buildCli, forEachStore, freshGraphs, runCli, type StoreSpec, tempDir } from "./helpers.js";

const SIGNATURE = { signature: "def chargeCard(card)", path: "billing/cards.py" };
const CODE = [
  { id: "function:billing.chargecard", type: "Function", name: "chargeCard", properties: SIGNATURE },
  { id: "function:billing.charge_card", type: "Function", name: "charge_card" },
  { id: "file:billing", type: "File", name: "billing/cards.py" },
];

const reranker: Reranker = { score: async (_query, texts) => texts.map((t) => t.length) };
const hits = (result: SearchResult) => result.hits.map((h) => [h.kind, h.id, h.matched]);
const scores = (result: SearchResult) => result.hits.map((h) => h.score);
const descending = (values: number[]) => [...values].sort((a, b) => b - a);
const pause = () => new Promise((r) => setTimeout(r, 10));

beforeAll(buildCli);

it("prints the search hits from the CLI", () => {
  const kuzu = ["--store", "kuzu", "--uri", join(tempDir("sg-search-"), "cli.kuzu")];
  const env = { env: { SELFGRAPH_STORE: "", SELFGRAPH_URI: undefined } };
  expect(runCli([...kuzu, "insert", "facts", "-"], { ...env, input: JSON.stringify({ entities: CODE }) }).code).toBe(0);
  const found = runCli(
    [...kuzu, "search", "charge", "card", "--kind", "entity", "--type", "Function", "--k", "1"],
    env,
  );
  expect([found.code, (found.out as SearchResult).hits.map((h) => [h.id, h.passage])]).toEqual([
    0,
    [["function:billing.charge_card", null]],
  ]);
});

function suite(spec: StoreSpec): void {
  const open = freshGraphs(spec, "search");
  const codeGraph = async (options: SelfGraphOptions = {}): Promise<SelfGraph> => {
    const g = open(options);
    await g.insert.facts({ entities: CODE });
    for (const source of ["note", "copy"])
      await g.insert.text("Ann charges every card on Monday.", { source_id: source });
    return g;
  };

  it("search ranks entities and passages with code-aware words", async () => {
    const g = await codeGraph();
    const found = await g.search("charge card", { types: ["function", "File"] });
    expect(found.tiers).toEqual({ seeds: "bm25", rerank: "off" });
    expect(hits(found).filter((h) => h[0] === "entity")).toEqual([
      ["entity", "function:billing.charge_card", ["card", "charge"]],
      ["entity", "function:billing.chargecard", ["card", "charge"]],
      ["entity", "file:billing", ["card"]],
    ]);
    const passage = found.hits.find((h) => h.kind === "passage")!;
    expect([passage.entity, found.hits[0]!.passage, passage.matched]).toEqual([null, null, ["card", "charge"]]);
    expect(passage.passage!.text).toBe("Ann charges every card on Monday.");
    const hash = ids.contentHash(new TextEncoder().encode(passage.passage!.text));
    const versions = Object.fromEntries(["note", "copy"].map((s) => [s, ids.sourceVersionId(s, hash)]));
    const lowest = Object.values(versions)
      .map((sv) => ids.chunkId(sv, 0))
      .sort(comparePy)[0];
    expect([passage.id, versions[passage.passage!.source_id]]).toEqual([lowest, passage.passage!.source_version]);
    expect(scores(found)).toEqual(descending(scores(found)));
    expect(hits(await g.search("chargeCard", { kinds: ["entity"] })).slice(0, 2)).toEqual([
      ["entity", "function:billing.chargecard", ["card", "charge", "chargecard"]],
      ["entity", "function:billing.charge_card", ["card", "charge"]],
    ]);
    expect(hits(await g.search("cards.py", { types: ["function"], k: 1 }))).toEqual([
      ["entity", "function:billing.chargecard", ["cards", "py"]],
    ]);
    expect((await g.search("charge card", { kinds: ["passage"] })).hits.map((h) => h.kind)).toEqual(["passage"]);
  });

  it("search reranks the hits on one scale", async () => {
    const g = await codeGraph({ reranker });
    const custom = await g.search("charge card");
    expect([custom.tiers.rerank, custom.hits[0]!.id]).toEqual(["custom", "function:billing.chargecard"]);
    const off = await g.search("Monday charges", { rerank: "off" });
    const lexical = await g.search("Monday charges", { rerank: "lexical" });
    expect(lexical.tiers).toEqual({ seeds: "bm25", rerank: "lexical" });
    expect(lexical.hits.map((h) => h.id).sort()).toEqual(off.hits.map((h) => h.id).sort());
    expect(scores(lexical)).toEqual(descending(scores(lexical)));
    expect(scores(lexical)).not.toEqual(scores(off));
  });

  it("search reads the graph as of a time and skips replaced passages", async () => {
    const g = open();
    await g.insert.text("Ann paints murals.", { source_id: "note" });
    await pause();
    const before = new Date();
    await pause();
    await g.insert.text("Ann paints portraits.", { source_id: "note", replace_source: true });
    await g.insert.facts({ entities: [{ type: "Style", name: "Mural Painting" }] });
    const now = await g.search("paints", { kinds: ["passage"] });
    expect(now.hits.map((h) => h.passage!.text)).toEqual(["Ann paints portraits."]);
    const then = await g.search("murals", { known_at: before });
    expect(then.hits.flatMap((h) => (h.passage ? [h.passage.text] : []))).toEqual(["Ann paints murals."]);
    expect(then.hits.map((h) => h.id)).not.toContain("style:mural-painting");
    expect((await g.search("murals")).hits.map((h) => h.id)).toContain("style:mural-painting");
  });

  it("search validates its arguments", async () => {
    const g = open();
    const cases: Array<[string, object, string]> = [
      [" ", {}, "query cannot be empty"],
      ["a", { kinds: [] }, "kinds must name at least one kind"],
      ["a", { kinds: ["edge"] }, "kinds must be entity or passage, got 'edge'"],
      ["a", { types: [] }, "types must name at least one type"],
      ["a", { k: 0 }, "k must be >= 1, got 0"],
    ];
    for (const [query, options, message] of cases) await expect(g.search(query, options)).rejects.toThrow(message);
  });
}

await forEachStore("search", suite);
