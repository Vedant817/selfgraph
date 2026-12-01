import { mkdirSync, realpathSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { afterAll, beforeAll, expect, it, vi } from "vitest";

import { type Chunking, chunkMarkdown, chunkText, loadTokenizer } from "../src/chunking.js";
import { DEFAULT_SETTINGS, type LLMClient, type SelfGraph, ValidationError } from "../src/index.js";
import { callTool, close, configure } from "../src/mcp.js";
import { buildCli, freshGraphs, KUZU_SPEC, runCli, tempDir, tempKuzu, uniqueNs } from "./helpers.js";

const DOC =
  "Intro about Acme.\n\n# Guide #\nAnn works at Acme.\n\n```sh\n# not a heading\n```\n## Install\r\n" +
  "Ann installs the Widget.\n### \n#### Deep\nrocket text\n# Empty\n\n# Other\nlast";
const SECTIONS = ["", "Guide", "Guide > Install", "Guide > Install > Deep", "Other"];

const graph = freshGraphs(KUZU_SPEC, "md");

/**
 * Read a source version's stored chunk nodes in order.
 *
 * @param g (SelfGraph): the graph.
 * @param sv (string): the source version id.
 * @return (Promise<Record<string, unknown>[]>): the chunk nodes.
 */
async function storedChunks(g: SelfGraph, sv: string): Promise<Record<string, unknown>[]> {
  const rows = await g.store.childNodes(g.namespace, "SourceVersion", sv, "HAS_CHUNK", "Chunk");
  return rows.sort((a, b) => Number(a.index) - Number(b.index));
}

beforeAll(async () => {
  await loadTokenizer();
  buildCli();
});
afterAll(close);

it("chunkMarkdown splits on headings outside fences and keeps each section", () => {
  const chunks = chunkMarkdown(DOC);
  expect(chunks.map((c) => [c.index, c.section])).toEqual(SECTIONS.map((s, i) => [i, s]));
  const cps = Array.from(DOC);
  for (const c of chunks) expect(cps.slice(c.start_offset, c.end_offset).join("")).toBe(c.text);
  expect(chunks[1]?.text.endsWith("```sh\n# not a heading\n```\n")).toBe(true);
  const small = chunkMarkdown(DOC, { max_tokens: 4, overlap_tokens: 1 });
  expect(small.length).toBeGreaterThan(chunks.length);
  for (const section of SECTIONS) {
    const own = chunks.filter((c) => c.section === section);
    const start = Math.min(...own.map((c) => c.start_offset));
    const end = Math.max(...own.map((c) => c.end_offset));
    for (const c of small.filter((s) => s.section === section)) {
      expect(c.start_offset >= start && c.end_offset <= end).toBe(true);
    }
  }
  expect(chunkText(DOC)[0]?.section).toBeUndefined();
  expect(chunkMarkdown("  \n")).toEqual([]);
  expect(() => chunkMarkdown("", { max_tokens: 0 })).toThrow("max_tokens must be at least 1");
});

it("markdown chunking stores sections and shows them above passages", async () => {
  const g = graph();
  const plain = await g.insert.text(DOC, { source_id: "plain" });
  expect((await storedChunks(g, plain.source_version!))[0]).not.toHaveProperty("section");
  const result = await g.insert.text(DOC, { source_id: "guide", chunking: "markdown" });
  const stored = await storedChunks(g, result.source_version!);
  expect(stored.map((c) => c.section)).toEqual(SECTIONS);
  expect(stored[2]?.id).toBe(`${result.source_version}:chunk:2`);
  const lines = (await g.retrieve("Ann widget install")).context.split("\n");
  const at = lines.indexOf("SOURCE | [section: Guide > Install]");
  expect(lines.slice(at + 1, at + 3)).toEqual(["SOURCE | ## Install", "SOURCE | Ann installs the Widget."]);
});

it("numbered retrieve numbers the section line with its passage", async () => {
  const g = graph();
  const sv = (await g.insert.text(DOC, { source_id: "guide", chunking: "markdown" })).source_version;
  const plain = await g.retrieve("Ann widget install");
  const result = await g.retrieve("Ann widget install", { numbered: true });
  const install = result.evidence?.find((r) => r.id === `${sv}:chunk:2`);
  expect(install?.kind).toBe("passage");
  expect(install?.text).toBe("[section: Guide > Install]\n## Install\r\nAnn installs the Widget.");
  const n = install?.n;
  const lines = result.context.split("\n");
  const at = lines.indexOf(`SOURCE #${n} | [section: Guide > Install]`);
  expect(lines.slice(at + 1, at + 3)).toEqual([`SOURCE #${n} | ## Install`, `SOURCE #${n} | Ann installs the Widget.`]);
  expect(plain.context).toBe(lines.map((line) => line.replace(/ #[0-9]+ \| /, " | ")).join("\n"));
  expect(new Set(lines.map((line) => line.split(" | ", 1)[0])).size).toBe(result.evidence?.length);
  expect((await g.checkCitations(`Ann installs the Widget [${n}].`, result)).ok).toBe(true);
});

it("markdown chunking reaches the LLM, sync, the CLI, and MCP", async () => {
  const calls: string[] = [];
  const llm: LLMClient = {
    async generate({ output }) {
      const fields = (output as unknown as { shape: Record<string, unknown> }).shape;
      if ("entities" in fields) calls.push("entities");
      const reply =
        "entities" in fields
          ? { entities: ["Ann", "Acme"].map((name) => ({ type: "T", name, aliases: [] })) }
          : "relations" in fields
            ? { relations: [{ from_name: "Ann", type: "WORKS_AT", to_name: "Acme", properties: {}, event_time: null }] }
            : "preferences" in fields
              ? { preferences: [] }
              : { decisions: [] };
      return reply as never;
    },
  };
  const g = graph({ llm, extraction: "llm" });
  const result = await g.insert.text(DOC, { source_id: "guide", chunking: "markdown" });
  expect(calls).toHaveLength(5);
  const ids = new Set((await storedChunks(g, result.source_version!)).map((c) => c.id));
  const cited = (await g.relations.evidence(result.relations[0]!.id)).items.map((e) => e.chunk_id);
  expect(cited.length > 0 && cited.every((id) => ids.has(id))).toBe(true);
  const synced = await g.insert.sync({ other: DOC }, { chunking: "markdown" });
  expect((await storedChunks(g, synced.sources[0]!.source_version!))[4]?.section).toBe("Other");
  for (const call of [
    () => g.insert.text(DOC, { chunking: "words" as Chunking }),
    () => g.insert.sync({}, { chunking: "words" as Chunking }),
  ]) {
    const error = await call().catch((exc: unknown) => exc);
    expect(error).toBeInstanceOf(ValidationError);
    expect(error).toMatchObject({
      message: "chunking must be one of tokens, markdown, got 'words'",
      code: "invalid_argument",
      field: "chunking",
    });
  }

  const kuzu = ["--store", "kuzu", "--uri", join(tempDir("sg-md-cli-"), "cli.kuzu")];
  const inserted = runCli([...kuzu, "insert", "text", DOC, "--source-id", "cli", "--chunking", "markdown"]);
  expect(inserted.code, inserted.err).toBe(0);
  const viaCli = runCli([...kuzu, "retrieve", "Ann", "widget", "install"]).out as { context: string };
  expect(viaCli.context).toContain("SOURCE | [section: Guide > Install]\nSOURCE | ## Install");
  const bad = runCli([...kuzu, "sync", ".", "--chunking", "words"]);
  expect(bad.code).toBe(2);
  expect(bad.err).toContain("--chunking got 'words'; choose from tokens, markdown");
  expect(bad.err).toContain("field: chunking");

  await configure({ ...DEFAULT_SETTINGS, store: "kuzu", uri: tempKuzu("sg-md-mcp-"), namespace: uniqueNs("md") });
  expect((await callTool("insert_text", { text: DOC, source_id: "mcp", chunking: "markdown" })).isError).toBe(false);
  const viaMcp = (await callTool("retrieve", { query: "Ann widget install" })).result as { context: string };
  expect(viaMcp.context).toContain("SOURCE | [section: Guide > Install]\nSOURCE | ## Install");
  const root = realpathSync(tempDir("sg-md-sync-"));
  mkdirSync(join(root, "notes"));
  writeFileSync(join(root, "notes", "guide.md"), DOC);
  expect((await callTool("use_namespace", { namespace: uniqueNs("md_sync") })).isError).toBe(false);
  const cwd = vi.spyOn(process, "cwd").mockReturnValue(root);
  try {
    expect((await callTool("sync_folder", { directory: "notes", chunking: "markdown" })).isError).toBe(false);
    const viaSync = (await callTool("retrieve", { query: "Ann widget install", numbered: true })).result as {
      context: string;
    };
    expect(viaSync.context).toMatch(/^SOURCE #[0-9]+ \| \[section: Guide > Install\]$/m);
  } finally {
    cwd.mockRestore();
  }
});
