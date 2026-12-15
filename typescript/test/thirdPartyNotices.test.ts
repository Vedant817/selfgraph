import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const NOTICES = "THIRD_PARTY_NOTICES.md";
const bundled = [
  ...readFileSync(join(ROOT, "tsup.config.ts"), "utf8")
    .match(/noExternal:\s*\[([^\]]*)\]/)![1]!
    .matchAll(/"([^"]+)"/g),
].map((m) => m[1]!);

/**
 * Collapse whitespace and quote styles so a license compares equal however it was wrapped.
 *
 * @param text (string): the license text.
 * @return (string): the normalized text.
 */
const normalize = (text: string): string => text.replace(/[“”]/g, '"').replace(/\s+/g, " ").trim();

describe("the published package", () => {
  it("ships the notice of every package the build inlines", () => {
    const pkg = JSON.parse(readFileSync(join(ROOT, "package.json"), "utf8")) as { files: string[] };
    expect(pkg.files).toContain(NOTICES);
    const notices = existsSync(join(ROOT, NOTICES)) ? readFileSync(join(ROOT, NOTICES), "utf8") : "";
    expect(bundled.length).toBeGreaterThan(0);
    for (const name of bundled) {
      const section = notices.split(/^## /m).find((part) => part.startsWith(`${name}\n`));
      expect(section, name).toContain("Permission is hereby granted");
      const license = join(ROOT, "node_modules", name, "LICENSE");
      if (existsSync(license)) expect(normalize(section!)).toContain(normalize(readFileSync(license, "utf8")));
    }
  });
});
