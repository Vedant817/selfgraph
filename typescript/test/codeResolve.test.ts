import { cpSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
const RESOLVED = [
  ["CALLS", "method:py/basic/a.py:widget.run", "function:py/basic/a.py:helper"],
  ["CONSTRUCTS", "method:py/basic/a.py:service.__init__", "class:py/basic/a.py:widget"],
  ["CONSTRUCTS", "function:py/basic/main.py:main", "class:py/basic/a.py:widget"],
  ["CALLS", "function:py/basic/main.py:main", "function:py/basic/a.py:helper"],
  ["CALLS", "function:py/basic/main.py:nested", "function:py/basic/main.py:nested.helper"],
  ["IMPORTS", "file:py/basic/main.py", "file:py/basic/a.py"],
  ["IMPORTS", "file:py/basic/main.py", "file:py/basic/b/util.py"],
  ["CALLS", "function:py/pkg/user.py:main", "function:py/pkg/impl.py:run"],
  ["IMPORTS", "file:py/pkg/user.py", "file:py/pkg/db.py"],
  ["IMPORTS", "file:py/pkg/__init__.py", "file:py/pkg/impl.py"],
  ["IMPORTS", "file:ts/app.ts", "file:ts/lib/widget.ts"],
  ["IMPORTS", "file:ts/app.ts", "file:ts/lib/helpers.ts"],
  ["REEXPORTS", "file:ts/lib/index.ts", "file:ts/lib/widget.ts"],
  ["REEXPORTS", "file:ts/lib/index.ts", "file:ts/lib/helpers.ts"],
  ["CONSTRUCTS", "function:ts/app.ts:main", "class:ts/lib/widget.ts:widget"],
  ["CALLS", "function:ts/app.ts:main", "function:ts/lib/widget.ts:make"],
  ["CALLS", "function:js/main.js:total", "function:js/math.js:add"],
];
const REFUSED = [
  "function:py/basic/main.py:mystery",
  "function:py/basic/main.py:save_all",
  "function:py/basic/main.py:shadowed",
  "function:ts/app.ts:untyped",
];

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
  const copy = tempDir("sg-code-reresolve-");

  it("re-resolves callers when a callee changes and retires their edges when it is deleted", async () => {
    const root = join(copy, "proj");
    cpSync(join(RESOLVE, "py", "basic"), root, { recursive: true });
    const g = open();
    await g.code.index(root);
    const call = "CALLS function:main.py:main function:a.py:helper";
    const keys = async () => (await relations(g)).map((r) => `${r.type} ${r.from_entity} ${r.to_entity}`);
    expect(await keys()).toContain(call);
    const a = join(root, "a.py");
    writeFileSync(a, readFileSync(a, "utf-8").replace("def helper", "def adjust"));
    let result = await g.code.index(root);
    const changed = () => result.files.filter((f) => f.status !== "unchanged").map((f) => [f.path, f.status]);
    expect(changed()).toEqual([
      ["a.py", "updated"],
      ["main.py", "updated"],
    ]);
    expect(result.files.find((f) => f.path === "main.py")!.source_diff!.retired).toHaveLength(1);
    expect(await keys()).not.toContain(call);
    rmSync(a);
    result = await g.code.index(root);
    expect(changed()).toEqual([
      ["a.py", "removed"],
      ["main.py", "updated"],
    ]);
    const into = (await relations(g)).filter((r) => /^(file|class|function):a\.py/.test(r.to_entity));
    expect(into).toEqual([]);
    const again = await g.code.index(root);
    expect([...new Set(again.files.map((f) => f.status))]).toEqual(["unchanged"]);
  });

  it("resolves calls and imports across files through what each file imports", async () => {
    const g = open();
    const result = await g.code.index(RESOLVE);
    expect(result.warnings.filter((w) => w.code === "placeholder_created")).toEqual([]);
    expect((await g.entities.get("function:js/math.js:add"))?.placeholder).toBe(false);
    const rows = await relations(g);
    const byKey = new Map(rows.map((r) => [`${r.type} ${r.from_entity} ${r.to_entity}`, r.properties]));
    expect(RESOLVED.map((e) => e.join(" ")).filter((k) => !byKey.has(k))).toEqual([]);
    const refused = rows.filter(
      (r) => (r.type === "CALLS" || r.type === "CONSTRUCTS") && REFUSED.includes(r.from_entity),
    );
    expect(refused).toEqual([]);
    expect(byKey.get("CALLS function:py/basic/main.py:main function:py/basic/a.py:helper")).toEqual({
      lines: [7],
      resolution: "import",
    });
    expect(byKey.get("IMPORTS file:js/main.js file:js/math.js")).toEqual({ lines: [1, 2], resolution: "path" });
    const how = new Set(rows.filter((r) => "resolution" in r.properties).map((r) => r.properties.resolution));
    expect([...how].sort()).toEqual(["import", "path", "scope"]);
    const sites = new Set(rows.filter((r) => r.type === "CALL_SITE").map((r) => r.to_entity));
    expect([sites.has("callsite:py/basic/a.py:helper"), sites.has("callsite:py/basic/main.py:thing.run")]).toEqual([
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
