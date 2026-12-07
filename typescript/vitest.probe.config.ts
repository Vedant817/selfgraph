import { defineConfig } from "vitest/config";

import { scmText } from "./vitest.config";

export default defineConfig({
  root: "..",
  plugins: [scmText],
  server: { fs: { allow: [".."] } },
  test: { include: ["scripts/probes/**/*.probe.ts"], fileParallelism: false, testTimeout: 60_000 },
});
