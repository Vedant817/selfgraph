import { spawnSync } from "node:child_process";
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  statSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { devNull } from "node:os";
import { delimiter, join } from "node:path";

import { beforeAll, describe, expect, it } from "vitest";

import { HOOK_COMMAND } from "../src/install.js";
import { SETTING_KEYS } from "../src/runtime.js";
import { buildCli, runCli, tempDir } from "./helpers.js";

const HOOKS = ["post-commit", "post-merge", "post-checkout"];
const BLOCK =
  "# >>> selfgraph code hook >>>\n" +
  "(npx --no @hydradb/selfgraph code index .) </dev/null >/dev/null 2>&1 &\n" +
  "# <<< selfgraph code hook <<<\n";
const base = tempDir("sg-hook-");
const ENV: Record<string, string | undefined> = {
  ...Object.fromEntries(
    Object.keys(process.env)
      .filter((k) => k.startsWith("GIT_"))
      .map((k) => [k, undefined]),
  ),
  ...Object.fromEntries(SETTING_KEYS.map((key) => [`SELFGRAPH_${key.toUpperCase()}`, undefined])),
  GIT_CONFIG_GLOBAL: devNull,
  GIT_CONFIG_NOSYSTEM: "1",
  GIT_CEILING_DIRECTORIES: base,
  HOME: base,
};

/**
 * Run git with no global config and no inherited GIT_* variables.
 *
 * @param cwd (string): the folder to run in.
 * @param args (string[]): the git arguments.
 * @param extra (Record<string, string>): more environment variables.
 * @return (ReturnType<typeof spawnSync>): the finished process.
 */
function git(cwd: string, args: string[], extra: Record<string, string> = {}) {
  const env: Record<string, string | undefined> = { ...process.env, ...ENV, ...extra };
  for (const key of Object.keys(env)) if (env[key] === undefined) delete env[key];
  return spawnSync("git", args, { cwd, env, encoding: "utf8" });
}

/**
 * Make a new git repository.
 *
 * @return (string): its working tree.
 */
function repo(): string {
  const root = join(mkdtempSync(join(base, "case-")), "repo");
  mkdirSync(root);
  git(root, ["init", "-q"]);
  return root;
}

/**
 * Run the built CLI's code hook install command in a folder.
 *
 * @param cwd (string): the folder.
 * @param args (string[]): the arguments after install.
 * @return ({ code: number; out: string[]; err: string }): the exit code, stdout lines, and stderr.
 */
function hook(cwd: string, args: string[] = []) {
  const res = runCli(["code", "hook", "install", ...args], { cwd, env: ENV });
  return { code: res.code, out: String(res.out).split("\n").filter(Boolean), err: res.err };
}

beforeAll(buildCli);

describe("code hook install", () => {
  it("writes three executable hooks that index in the background, idempotently", () => {
    const root = repo();
    const first = hook(root);
    expect(first.code).toBe(0);
    expect(first.out).toEqual(HOOKS.map((name) => `${name}: wrote .git/hooks/${name}`));
    for (const name of HOOKS) {
      const path = join(root, ".git/hooks", name);
      expect(readFileSync(path, "utf8")).toBe(`#!/bin/sh\n${BLOCK}`);
      if (process.platform !== "win32") expect(statSync(path).mode & 0o100).toBe(0o100);
    }
    expect(hook(root).out).toEqual(HOOKS.map((name) => `${name}: unchanged .git/hooks/${name}`));
    expect(HOOK_COMMAND).toEqual(["npx", "--no", "@hydradb/selfgraph"]);
  });

  it("passes flags, roots and folder, and replaces its block on reinstall", () => {
    const root = repo();
    mkdirSync(join(root, "app/src"), { recursive: true });
    const app = join(root, "app");
    const args = ["src", ".", "--store", "kuzu", "--uri", "code db.kuzu", "--namespace", "it's"];
    expect(hook(app, args).out[0]).toBe("post-commit: wrote ../.git/hooks/post-commit");
    const run =
      "(cd app && npx --no @hydradb/selfgraph --store kuzu --uri 'code db.kuzu' --namespace 'it'\"'\"'s' code index src .)";
    expect(readFileSync(join(root, ".git/hooks/post-merge"), "utf8").split("\n")[2]).toBe(
      `${run} </dev/null >/dev/null 2>&1 &`,
    );
    hook(app, ["--namespace", "other", "--auth", "ignored"]);
    const text = readFileSync(join(root, ".git/hooks/post-merge"), "utf8");
    expect(text.split("selfgraph code hook >>>")).toHaveLength(2);
    expect(text).toContain("(cd app && npx --no @hydradb/selfgraph --namespace other code index .)");
  });

  it("keeps other hook lines, removes only its own, and honours core.hooksPath", () => {
    const root = repo();
    writeFileSync(join(root, ".git/hooks/post-commit"), "#!/bin/sh\necho mine");
    hook(root);
    expect(readFileSync(join(root, ".git/hooks/post-commit"), "utf8")).toBe(`#!/bin/sh\necho mine\n${BLOCK}`);
    const removed = hook(root, ["--remove"]);
    expect(removed.out).toEqual([
      "post-commit: wrote .git/hooks/post-commit",
      "post-merge: removed .git/hooks/post-merge",
      "post-checkout: removed .git/hooks/post-checkout",
    ]);
    expect(readFileSync(join(root, ".git/hooks/post-commit"), "utf8")).toBe("#!/bin/sh\necho mine\n");
    expect(existsSync(join(root, ".git/hooks/post-merge"))).toBe(false);
    expect(hook(root, ["--remove"]).out).toEqual(["post-commit: unchanged .git/hooks/post-commit"]);
    git(root, ["config", "core.hooksPath", "githooks"]);
    expect(hook(root).out[0]).toBe("post-commit: wrote githooks/post-commit");
    expect(readFileSync(join(root, "githooks/post-checkout"), "utf8")).toBe(`#!/bin/sh\n${BLOCK}`);
  });

  it("refuses credentials, missing roots, and a folder outside a git repository", () => {
    const root = repo();
    for (const [args, message, field] of [
      [["--store", "neo4j", "--uri", "bolt://localhost:7687", "--auth", "u:p"], "--auth holds a credential", "auth"],
      [["--store", "neo4j", "--uri", "bolt://u:p@localhost:7687"], "--uri holds a credential", "uri"],
      [["missing"], "'missing' is not a directory", "directories"],
    ] as const) {
      const res = hook(root, [...args]);
      expect([res.code, res.out]).toEqual([2, []]);
      expect(res.err).toContain(message);
      expect(res.err).toContain(`field: ${field}`);
    }
    expect(existsSync(join(root, ".git/hooks/post-commit"))).toBe(false);
    const outside = hook(join(root, ".."));
    expect(outside.code).toBe(2);
    expect(outside.err).toContain("error[invalid_argument]: the current folder is not in a git working tree");
  });

  it("refuses hooks the block cannot run in and appends to sh-compatible ones", () => {
    for (const [text, message] of [
      ['#!/usr/bin/env python3\nprint("mine")\n', "runs with python3, not sh"],
      ["#!/usr/bin/env -S node --no-warnings\nconsole.log(1)\n", "runs with node, not sh"],
      ['#!/bin/sh\nexec npx lefthook run post-commit "$@"\n', "can stop at exec or exit"],
      ['#!/bin/sh\nif true; then\n  exec pre-commit "$@"\nfi\n', "can stop at exec or exit"],
      ["#!/bin/bash\necho mine\nexit 0\n\n# done\n", "can stop at exec or exit"],
    ] as const) {
      const root = repo();
      writeFileSync(join(root, ".git/hooks/post-merge"), text);
      const res = hook(root);
      expect([res.code, res.out]).toEqual([2, []]);
      expect(res.err).toContain(`error[invalid_argument]: .git/hooks/post-merge ${message}`);
      expect(readFileSync(join(root, ".git/hooks/post-merge"), "utf8")).toBe(text);
      expect(existsSync(join(root, ".git/hooks/post-commit"))).toBe(false);
    }
    const root = repo();
    const text = "#!/usr/bin/env bash\nexec >&2\necho mine\n";
    writeFileSync(join(root, ".git/hooks/post-commit"), text);
    expect(hook(root).code).toBe(0);
    expect(readFileSync(join(root, ".git/hooks/post-commit"), "utf8")).toBe(`${text}${BLOCK}`);
  });

  it.skipIf(process.platform === "win32")("never writes through a symlinked hook", () => {
    for (const dangling of [false, true]) {
      const root = repo();
      const script = join(root, "scripts/post-commit.sh");
      mkdirSync(join(root, "scripts"));
      if (!dangling) writeFileSync(script, "#!/bin/sh\necho team\n");
      symlinkSync(script, join(root, ".git/hooks/post-commit"));
      const res = hook(root);
      expect([res.code, res.out]).toEqual([2, []]);
      expect(res.err).toContain("error[invalid_argument]: .git/hooks/post-commit is a symlink");
      expect(existsSync(script) ? readFileSync(script, "utf8") : null).toBe(dangling ? null : "#!/bin/sh\necho team\n");
    }
  });

  it.skipIf(process.platform === "win32")("runs the index on commit without waiting or failing", async () => {
    const root = repo();
    const bin = mkdtempSync(join(base, "bin-"));
    const ran = join(bin, "ran");
    writeFileSync(join(bin, "npx"), `#!/bin/sh\nprintf "%s\\n" "$PWD" "$@" > "${ran}"\nexit 1\n`);
    chmodSync(join(bin, "npx"), 0o755);
    mkdirSync(join(root, "lib"));
    hook(join(root, "lib"), ["--namespace", "app"]);
    writeFileSync(join(root, "lib/a.py"), "x = 1\n");
    git(root, ["add", "lib/a.py"]);
    const path = `${bin}${delimiter}${process.env.PATH}`;
    const done = git(root, ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], { PATH: path });
    expect(done.status).toBe(0);
    const deadline = Date.now() + 20_000;
    while (!(existsSync(ran) && readFileSync(ran, "utf8").split("\n").length === 9) && Date.now() < deadline)
      await new Promise((resolve) => setTimeout(resolve, 50));
    const lines = readFileSync(ran, "utf8").split("\n");
    expect(realpathSync(lines[0]!)).toBe(realpathSync(join(root, "lib")));
    expect(lines.slice(1, -1)).toEqual(["--no", "@hydradb/selfgraph", "--namespace", "app", "code", "index", "."]);
  });
});
