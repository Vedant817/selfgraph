import { execFile } from "node:child_process";
import { realpathSync } from "node:fs";
import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";
import { ValidationError } from "../errors.js";
import { MAX_ROOTS } from "./files.js";

const git = promisify(execFile);

/** Resolve local repository URLs before any fetch. @param root (string): a source URL or path. @return (string): a checked canonical URL or the unchanged remote URL or local path. */
export function checkedSource(root: string): string {
  if (typeof root !== "string" || !root.toLowerCase().startsWith("file:")) return root;
  try {
    const match = /^file:(?:[/]{2}([^/]*))?([^?#]*)(.*)$/i.exec(root)!;
    if (!match || !["", "localhost"].includes(match[1] ?? "") || !match[2] || match[3]) throw new Error();
    const source = realpathSync(resolve(decodeURIComponent(match[2]!)));
    const base = realpathSync(process.cwd());
    if (source !== base && !source.startsWith(base.replace(/[\\/]+$/, "") + sep)) throw new Error();
    return pathToFileURL(source).href;
  } catch {
    throw new ValidationError("local code repository must resolve inside the working directory", { field: "roots" });
  }
}

/** Recognize a git URL and derive its repository name. @param root (string): a root. @return (string | null): its name or null for a local path. */
export function remoteName(root: string): string | null {
  if (typeof root !== "string") return null;
  let path: string;
  if (root.toLowerCase().startsWith("file:")) {
    path = /^file:(?:[/]{2}[^/]*)?(.*)$/i.exec(root)![1]!;
  } else if (/^(?:https?|ssh|git):[/]{2}/.test(root)) {
    const rest = root.slice(root.indexOf("://") + 3);
    path = (rest.includes("/") ? rest.slice(rest.indexOf("/") + 1) : "").split(/[?#]/)[0]!;
  } else if (/^[^/\s:]+@[^/\s:]+:.+/.test(root)) {
    path = root.slice(root.indexOf(":") + 1);
  } else return null;
  const name = path
    .replace(/\/+$/, "")
    .split("/")
    .at(-1)!
    .replace(/\.git$/, "");
  if (!name || name === "." || name === ".." || name.includes("\\")) {
    throw new ValidationError("remote code root must name a repository", { field: "roots" });
  }
  return name;
}

/** Fetch remote roots for one run and always remove them. @param roots (string[]): local paths or git URLs. @param ref (string | null): branch, tag or commit. @param run (function): indexing callback. @return (Promise<T>): the callback result. */
export async function withRoots<T>(
  roots: string[],
  ref: string | null | undefined,
  run: (paths: string[], remote: Map<string, string>) => Promise<T>,
): Promise<T> {
  if (!roots.length || roots.length > MAX_ROOTS) {
    throw new ValidationError(`code index takes between 1 and ${MAX_ROOTS} root directories, got ${roots.length}`);
  }
  if (ref != null && (typeof ref !== "string" || !ref || ref.startsWith("-") || ref.includes("\0"))) {
    throw new ValidationError("ref must be a non-empty git ref that does not start with '-'", { field: "ref" });
  }
  const names = roots.map(remoteName);
  if (ref != null && !names.some(Boolean)) {
    throw new ValidationError("ref requires a remote code root", { field: "ref" });
  }
  const temps: string[] = [];
  const paths = [...roots];
  const remote = new Map<string, string>();
  try {
    for (const [index, name] of names.entries()) {
      if (name === null) continue;
      const temp = await mkdtemp(join(tmpdir(), "selfgraph-code-"));
      temps.push(temp);
      const path = join(await realpath(temp), name);
      try {
        for (const args of [
          ["init", "--quiet", path],
          ["-C", path, "fetch", "--quiet", "--depth", "1", "--", roots[index]!, ref ?? "HEAD"],
          ["-C", path, "checkout", "--quiet", "--detach", "FETCH_HEAD"],
        ])
          await git("git", args);
      } catch {
        throw new ValidationError(
          "cannot fetch remote code root; install git and check the repository, ref, and git access",
          { field: "roots" },
        );
      }
      paths[index] = path;
      remote.set(path, name);
    }
    return await run(paths, remote);
  } finally {
    for (const temp of temps) await rm(temp, { recursive: true, force: true });
  }
}
