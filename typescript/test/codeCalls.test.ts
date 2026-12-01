import { expect, it } from "vitest";
import type { FileModel } from "../src/code/model.js";
import { parseFile } from "../src/code/parse.js";

/**
 * Parse an inline source.
 *
 * @param language (string): the language id.
 * @param path (string): the file path, relative to its root.
 * @param text (string): the source.
 * @return (Promise<FileModel>): the parsed file.
 */
function parse(language: string, path: string, text: string): Promise<FileModel> {
  return parseFile({ root: 0, path, source_id: path, language, text });
}

/**
 * List a parsed file's module references as tuples.
 *
 * @param model (FileModel): the parsed file.
 * @return ([string, string, boolean, number][]): the specifier, module name, relative flag, and line of each reference.
 */
function modules(model: FileModel): [string, string, boolean, number][] {
  return model.modules.map((m) => [m.specifier, m.module, m.relative, m.span.line]);
}

it("records the callee as written and the declaration that makes each call", async () => {
  const out = await parse(
    "python",
    "m.py",
    "class K:\n    def m(self):\n        self.n(os.path.join('a'))\n        def inner():\n            g()\nh(  x )\n",
  );
  expect(out.calls.map((c) => [c.callee, c.caller, c.span.line])).toEqual([
    ["self.n", 1, 3],
    ["os.path.join", 1, 3],
    ["g", 2, 5],
    ["h", null, 6],
  ]);
  expect(out.calls[1]!.excerpt).toBe("os.path.join('a')");
  const ts = await parse(
    "typescript",
    "m.ts",
    "class A { m() { new Map<string, number>(); this.q?.(1); } }\nconst f = () => g();\n",
  );
  expect(ts.calls.map((c) => [c.callee, c.caller])).toEqual([
    ["Map", 1],
    ["this.q", 1],
    ["g", 2],
  ]);
  expect([ts.modules, ts.notices]).toEqual([[], []]);
});

it("turns Python imports into module names and resolves relative ones against the file", async () => {
  const text = "import os, a.b as c\nfrom ..pkg.mod import x\nfrom . import y\nfrom .z import w\nfrom ... import top\n";
  expect(modules(await parse("python", "src/app/m.py", text))).toEqual([
    ["os", "os", false, 1],
    ["a.b", "a.b", false, 1],
    ["..pkg.mod", "src/pkg/mod", true, 2],
    [".", "src/app", true, 3],
    [".z", "src/app/z", true, 4],
    ["...", ".", true, 5],
  ]);
  expect((await parse("python", "m.py", "import os\nos.getcwd()\n")).calls[0]!.callee).toBe("os.getcwd");
});

it("turns TypeScript imports and re-exports into module names", async () => {
  const text =
    'import a, { b } from "./b";\nimport type { T } from "../../t";\nexport * from "@lib/x";\n' +
    "export { y as z } from './y';\nexport const k = 1;\n";
  const out = await parse("typescript", "src/a/m.ts", text);
  expect(modules(out)).toEqual([
    ["./b", "src/a/b", true, 1],
    ["../../t", "t", true, 2],
    ["@lib/x", "@lib/x", false, 3],
    ["./y", "src/a/y", true, 4],
  ]);
  expect(out.modules[3]!.excerpt).toBe("export { y as z } from './y';");
});

it("records JavaScript require and dynamic import as module references, not calls", async () => {
  const text = 'const x = require("./x");\nconst y = require(name);\nimport("../z").then((r) => r.go());\nnew C();\n';
  const out = await parse("javascript", "lib/m.js", text);
  expect(modules(out)).toEqual([
    ["./x", "lib/x", true, 1],
    ["../z", "z", true, 3],
  ]);
  expect(out.modules[0]!.excerpt).toBe('require("./x")');
  expect(out.calls.map((c) => c.callee)).toEqual(["require", 'import("../z").then', "r.go", "C"]);
});

it("gives at most twenty syntax error notices, one per line, in line order", async () => {
  const out = await parse("python", "m.py", "f(1 2)\n".repeat(25));
  expect(out.notices.map((n) => n.line)).toEqual(Array.from({ length: 20 }, (_, i) => i + 1));
  expect(new Set(out.notices.map((n) => `${n.path} ${n.code}`))).toEqual(new Set(["m.py syntax_error"]));
  expect(out.notices[0]!.message).toBe("line 1 has a syntax error");
  const missing = (await parse("python", "m.py", "x = 1\ndef f(:\n    pass\n")).notices;
  expect(missing).toEqual([{ path: "m.py", line: 2, code: "syntax_error", message: "line 2 has a missing )" }]);
});
