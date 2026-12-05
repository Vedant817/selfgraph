import { readdirSync, readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { TOOLS } from "../src/mcp.js";

/**
 * Read a repository file as text.
 *
 * @param path (string): path from the repository root.
 * @return (string): the text.
 */
const read = (path: string): string => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

it("states the registered tool count in the MCP docs", () => {
  const stated = /Both servers register the same (\d+) tools\./.exec(read("docs/mcp.md"));
  expect(Number(stated?.[1])).toBe(TOOLS.length);
});

it("names every registered tool in the MCP docs", () => {
  const doc = read("docs/mcp.md");
  expect(TOOLS.map((t) => t.name).filter((name) => !doc.includes(`\`${name}\``))).toEqual([]);
});

it("lists every example in the examples README", () => {
  const readme = read("examples/README.md");
  const files = [
    ...readdirSync(new URL("../../examples", import.meta.url)).filter((f) => f.endsWith(".py")),
    ...readdirSync(new URL("../examples", import.meta.url)).filter((f) => f.endsWith(".mjs")),
  ];
  expect(files.length).toBeGreaterThan(0);
  expect(files.filter((f) => !readme.includes(`\`${f}\``)).sort()).toEqual([]);
});
