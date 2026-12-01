import { expect, it } from "vitest";

import { rerankTier } from "../src/access.js";
import { surfaceHint } from "../src/errors.js";
import type { Embedder, LLMClient, Reranker, SelfGraph, SelfGraphOptions } from "../src/index.js";
import { forEachStore, freshGraphs, type StoreSpec } from "./helpers.js";

const LINKS = [
  ["WORKS_AT", "company:acme"],
  ["LIVES_IN", "city:paris"],
  ["LIKES", "fruit:mango"],
];
const PLACES = [
  { type: "Person", name: "Ann" },
  { type: "Company", name: "Acme" },
  { type: "City", name: "Paris" },
  { type: "Fruit", name: "Mango" },
];
const LEXICAL = [
  "GRAPH | Ann -[LIVES_IN]-> Paris",
  "GRAPH | Paris [City]",
  "GRAPH | Ann [Person]",
  "GRAPH | Ann -[WORKS_AT]-> Acme",
  "GRAPH | Ann -[LIKES]-> Mango",
  "GRAPH | Acme [Company]",
  "GRAPH | Mango [Fruit]",
];

const judge: LLMClient = { generate: async <T>(args: { output: { parse(v: unknown): T } }) => args.output.parse({}) };

class FakeEmbedder implements Embedder {
  readonly calls: string[][] = [];

  async embed(texts: string[]): Promise<number[][]> {
    this.calls.push([...texts]);
    return texts.map((t) => [t.toLowerCase().split("mango").length - 1, 1]);
  }
}

const reranker = (scores: number[] | null = null): Reranker => ({
  score: async (_query, texts) => scores ?? texts.map((t) => t.length),
});
const body = (line: string): string => line.slice(line.indexOf(" | ") + 3);

function suite(spec: StoreSpec): void {
  const open = freshGraphs(spec, "rerank");
  const places = async (options: SelfGraphOptions = {}): Promise<SelfGraph> => {
    const g = open(options);
    await g.insert.facts({ entities: PLACES });
    await g.insert.facts({
      relations: LINKS.map(([t, e]) => ({ from_entity: "person:ann", type: t!, to_entity: e! })),
    });
    return g;
  };

  it("levels pick the rerank tier and the cap lowers it", async () => {
    expect(open({ level: "light" }).tiers.rerank).toBe("off");
    expect(open({ level: "max", llm: judge }).tiers.rerank).toBe("lexical");
    expect(open({ level: "max", llm: judge, embedder: new FakeEmbedder() }).tiers.rerank).toBe("embeddings");
    const capped = open({ max_tier: "balanced", embedder: new FakeEmbedder(), rerank: "embeddings" });
    expect(capped.tiers.rerank).toBe("lexical");
    expect(open({ reranker: reranker() }).tiers.rerank).toBe("custom");
    expect(open({ reranker: reranker(), rerank: "lexical" }).tiers.rerank).toBe("lexical");
    expect(() => open({ rerank: "embeddings" })).toThrow(/rerank 'embeddings' needs an embedder/);
    expect(() => open({ reranker: {} as Reranker })).toThrow("reranker must have a score method, got object");
    await expect(open().retrieve("Ann", { rerank: "best" as "off" })).rejects.toThrow(
      "rerank must be one of off, lexical, embeddings, got 'best'",
    );
  });

  it("numbers and evidence follow the reranked order", async () => {
    const cited = await (await places()).retrieve("Ann Paris", { rerank: "lexical", numbered: true });
    expect(cited.evidence!.map((e) => e.n)).toEqual(LEXICAL.map((_, i) => i + 1));
    expect(cited.evidence!.map((e) => e.text)).toEqual(LEXICAL.map(body));
    expect(cited.context.split("\n").slice(0, 2)).toEqual([
      "GRAPH #1 | Ann -[LIVES_IN]-> Paris",
      "GRAPH #2 | Paris [City]",
    ]);
    expect([cited.evidence![1]!.kind, cited.evidence![1]!.id]).toEqual(["entity", "city:paris"]);
  });

  it("lexical reranks the context before the budget and keeps the subgraph", async () => {
    const g = await places();
    const off = await g.retrieve("Ann Paris");
    const ranked = await g.retrieve("Ann Paris", { rerank: "lexical" });
    expect(ranked.tiers.rerank).toBe("lexical");
    expect(ranked.context.split("\n")).toEqual(LEXICAL);
    expect(off.context.split("\n").sort()).toEqual([...LEXICAL].sort());
    expect([ranked.seeds, ranked.subgraph]).toEqual([off.seeds, off.subgraph]);
    const tight = (await g.retrieve("Ann Paris", { rerank: "lexical", budget_tokens: 22 })).context.split("\n");
    expect(tight).toEqual(LEXICAL.slice(0, tight.length));
    expect(tight).toContain("GRAPH | Paris [City]");
    expect((await g.retrieve("Ann Paris", { budget_tokens: 22 })).context).not.toContain("GRAPH | Paris [City]");
  });

  it("embeddings and a custom reranker order the records", async () => {
    const embedder = new FakeEmbedder();
    const g = await places({ embedder });
    const order = (await g.retrieve("mango")).context.split("\n").map(body);
    const lines = (await g.retrieve("mango", { rerank: "embeddings" })).context.split("\n");
    expect(lines.slice(0, 2)).toEqual(["GRAPH | Ann -[LIKES]-> Mango", "GRAPH | Mango [Fruit]"]);
    expect(embedder.calls).toEqual([["mango"], order]);
    const custom = (await (await places({ reranker: reranker() })).retrieve("Ann")).context.split("\n");
    expect(custom).toEqual([...custom].sort((a, b) => body(b).length - body(a).length));
    await expect((await places({ reranker: reranker([1]) })).retrieve("Ann")).rejects.toThrow(
      "reranker returned 1 scores for 7 records",
    );
    await expect((await places({ reranker: reranker(Array(7).fill(Number.NaN)) })).retrieve("Ann")).rejects.toThrow(
      "reranker scores must be finite numbers",
    );
  });
}

await forEachStore("rerank", suite);

it("rewords the rerank embedder hint for the CLI", () => {
  expect(() => rerankTier("embeddings", null, "max")).toThrow(
    "rerank 'embeddings' needs an embedder: pass embedder= to SelfGraph to rerank by embeddings",
  );
  expect(
    surfaceHint("rerank 'embeddings' needs an embedder: pass embedder= to SelfGraph to rerank by embeddings"),
  ).toBe("rerank 'embeddings' needs an embedder: which only the SDK can take; use --rerank lexical here");
});
