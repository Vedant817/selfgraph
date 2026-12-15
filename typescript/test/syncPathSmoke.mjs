import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DEFAULT_SETTINGS, SelfGraph } from "../dist/index.js";
import { callTool, close, configure } from "../dist/mcp.js";

const base = mkdtempSync(join(tmpdir(), "sg-sync-shipped-"));
const root = join(base, "project");
const text = "native read\r\né";
mkdirSync(root);
writeFileSync(join(root, "note.md"), text);
writeFileSync(join(base, "outside.md"), "OUTSIDE_SENTINEL");
symlinkSync(join(base, "outside.md"), join(root, "outside.md"), "file");
let received;
SelfGraph.connect = () => ({
  initialize: async () => {},
  close: async () => {},
  insert: {
    sync: async (sources) => {
      received = sources;
      return { sources: [], warnings: [] };
    },
  },
});
const cwd = process.cwd();
try {
  process.chdir(root);
  await configure({ ...DEFAULT_SETTINGS });
  const result = await callTool("sync_folder", { directory: "." });
  assert.equal(result.isError, false, JSON.stringify(result));
  assert.deepEqual({ ...received }, { "project/note.md": text, "project/outside.md": null });
  console.log("Shipped MCP descriptor checks passed");
} finally {
  process.chdir(cwd);
  await close();
  rmSync(base, { recursive: true, force: true });
}
