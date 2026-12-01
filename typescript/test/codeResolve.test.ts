import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { available } from "../src/code/parse.js";
import type { Relation, SelfGraph } from "../src/index.js";
import { freshGraphs, KUZU_SPEC, tempDir } from "./helpers.js";

const RESOLVE = fileURLToPath(new URL("../../tests/fixtures/code-resolve", import.meta.url));
const NESTED =
  "def helper():\n    return 1\n\n\ndef outer():\n    def helper():\n        return 2\n\n    return helper()\n\n\n" +
  "def run(helper, service):\n    service.save()\n    return helper()\n";
const TYPED =
  "function helper(): number {\n  return 1;\n}\nclass Box {}\nexport function make(run: () => void): Box {\n" +
  "  const inner = () => helper();\n  run();\n  inner();\n  return new Box();\n}\n";

/**
 * List a graph's current relations.
 *
 * @param g (SelfGraph): the graph.
 * @return (Promise<Relation[]>): the relations.
 */
async function relations(g: SelfGraph): Promise<Relation[]> {
  const out: Relation[] = [];
  for await (const r of g.relations.iterate()) out.push(r);
  return out;
}

describe.skipIf(!available("python") || !available("typescript"))("code call resolution in scope", () => {
  const open = freshGraphs(KUZU_SPEC, "code_scope");
  const dir = tempDir("sg-code-scope-");

  it("links plain calls to the declaration in scope as CALLS and CONSTRUCTS", async () => {
    const g = open();
    await g.code.index(RESOLVE);
    const rows = await relations(g);
    const resolved = rows
      .filter((r) => r.type === "CALLS" || r.type === "CONSTRUCTS")
      .map((r) => [r.type, r.from_entity, r.to_entity, r.properties]);
    expect(resolved.sort()).toEqual([
      [
        "CALLS",
        "method:py/basic/a.py:widget.run",
        "function:py/basic/a.py:helper",
        { lines: [7], resolution: "scope" },
      ],
      [
        "CONSTRUCTS",
        "method:py/basic/a.py:service.__init__",
        "class:py/basic/a.py:widget",
        { lines: [15], resolution: "scope" },
      ],
    ]);
    const sites = new Set(rows.filter((r) => r.type === "CALL_SITE").map((r) => r.to_entity));
    expect([sites.has("callsite:py/basic/a.py:helper"), sites.has("callsite:py/basic/a.py:self.widget.run")]).toEqual([
      true,
      true,
    ]);
  });

  it("prefers nested names and keeps variable and receiver calls as call sites", async () => {
    writeFileSync(join(dir, "m.py"), NESTED);
    writeFileSync(join(dir, "web.ts"), TYPED);
    const g = open();
    await g.code.index(dir);
    const rows = await relations(g);
    const resolved = rows
      .filter((r) => "resolution" in r.properties)
      .map((r) => [r.type, r.from_entity, r.to_entity, r.properties.resolution]);
    expect(resolved.sort()).toEqual([
      ["CALLS", "function:m.py:outer", "function:m.py:outer.helper", "scope"],
      ["CALLS", "function:web.ts:make", "function:web.ts:make.inner", "scope"],
      ["CALLS", "function:web.ts:make.inner", "function:web.ts:helper", "scope"],
      ["CONSTRUCTS", "function:web.ts:make", "class:web.ts:box", "scope"],
    ]);
    const sites = rows.filter((r) => r.type === "CALL_SITE" && r.from_entity === "function:m.py:run");
    expect(sites.map((r) => r.to_entity).sort()).toEqual(["callsite:m.py:helper", "callsite:m.py:service.save"]);
  });
});
