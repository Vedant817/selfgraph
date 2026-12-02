import { describe, expect, it } from "vitest";
import { live, PY, py } from "./conformance/helpers.js";
import { cutDecisionDeletes, cutDecisionUpdates } from "./conformance/ts_side.js";
import { tempKuzu } from "./helpers.js";

describe.skipIf(!PY)("cross-language conformance with the Python SDK", () => {
  it.skipIf(!live.get("kuzu"))(
    "keeps the steps of a decision update cut off at any write in both languages",
    async () => {
      const result = await cutDecisionUpdates(tempKuzu("selfgraph-conf-cut-"));
      for (const run of Object.values(result)) {
        expect(run.whole.rationale).toBe("new");
        expect(run.failed_cuts).toEqual([]);
      }
      expect(py("kuzu_cut_update", "-", "-")).toEqual(result);
    },
    180_000,
  );

  it.skipIf(!live.get("kuzu"))(
    "leaves no decision behind when a delete is cut off at any write in both languages",
    async () => {
      const result = await cutDecisionDeletes(tempKuzu("selfgraph-conf-cut-"));
      for (const run of Object.values(result)) {
        expect(run.whole.decisions).toEqual([]);
        expect(run.whole.step_nodes).toEqual([]);
        expect(run.failed_cuts).toEqual([]);
      }
      expect(py("kuzu_cut_delete", "-", "-")).toEqual(result);
    },
    180_000,
  );
});
