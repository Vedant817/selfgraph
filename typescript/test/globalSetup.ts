import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

/** Build the shipped entry points before any test worker starts. */
export default function setup(): void {
  if (process.env.SELFGRAPH_TEST_PREBUILT === "1") return;
  const build = spawnSync("npm", ["run", "build"], {
    cwd: fileURLToPath(new URL("..", import.meta.url)),
    stdio: "inherit",
  });
  if (build.status !== 0) throw new Error(`tsup build failed with status ${build.status}`);
}
