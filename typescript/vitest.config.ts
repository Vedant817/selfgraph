import { availableParallelism } from "node:os";

import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [
    {
      name: "scm-text",
      transform(code: string, id: string) {
        return id.endsWith(".scm") ? { code: `export default ${JSON.stringify(code)};`, map: null } : null;
      },
    },
  ],
  test: {
    include: ["test/**/*.test.ts"],
    testTimeout: 120_000,
    hookTimeout: 120_000,
    retry: 2,
    fileParallelism: true,
    pool: "forks",
    maxWorkers: Math.min(4, availableParallelism()),
    isolate: true,
    globalSetup: ["./test/globalSetup.ts"],
  },
});
