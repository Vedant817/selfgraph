import { comparePy } from "./internal/py.js";
import { epochMicros, fromIso } from "./internal/time.js";
import { L_ENTITY, L_MERGE, L_PROFILE, L_SOURCE_VERSION, L_TRACE } from "./labels.js";
import {
  type Certification,
  type DecisionTrace,
  type GraphDiff,
  type Relation,
  TIMELINE_CHANGES,
  type TimelineChange,
  type TimelineEvent,
} from "./models.js";
import { decodeTraces, edgesAt, keyset, preferenceOf, relationOf } from "./ops.js";
import type { GraphPrimitives, Props } from "./protocols.js";
import { decodeMerges } from "./resolution.js";
import { decodeEntity, decodeSourceVersion } from "./serde.js";

const order = (a: { id: string; revision: number }, b: { id: string; revision: number }): number =>
  comparePy(a.id, b.id) || a.revision - b.revision;

/**
 * The certifications made on or after this relation version was written, not copied from an earlier version.
 *
 * @param relation (Relation): the relation version.
 * @return (Certification[]): its own certifications.
 */
const ownCertifications = (relation: Relation): Certification[] =>
  relation.certifications.filter((c) => epochMicros(relation.created_at) <= epochMicros(c.at));

/**
 * Page through every node of one label in id order.
 *
 * @param runner (GraphPrimitives): the graph reader.
 * @param ns (string): the namespace.
 * @param label (string): the node label.
 * @return (AsyncGenerator<Props[]>): each non-empty page of node properties.
 */
function nodes(runner: GraphPrimitives, ns: string, label: string): AsyncGenerator<Props[]> {
  return keyset((after, limit) => runner.matchNodes(ns, label, { id_gt: after, limit }));
}

/**
 * Add the entities created and the relation versions written, retired, certified, or uncertified in the window.
 *
 * @param runner (GraphPrimitives): the graph reader.
 * @param ns (string): the namespace.
 * @param within ((stamp: Date | null) => boolean): whether a known time falls in the window.
 * @param result (GraphDiff): the diff to fill.
 * @return (Promise<void>): nothing.
 */
async function relations(
  runner: GraphPrimitives,
  ns: string,
  within: (stamp: Date | null) => boolean,
  result: GraphDiff,
): Promise<void> {
  const retired = new Map<string, Relation>();
  for await (const page of nodes(runner, ns, L_ENTITY)) {
    for (const row of page) {
      const entity = decodeEntity(row);
      if (within(entity.created_at)) result.entities_created.push(entity);
    }
    const from = page.map((row) => row.id as string);
    for (const row of await edgesAt(runner, ns, { from_label: L_ENTITY, to_label: L_ENTITY }, "from_in", from)) {
      const relation = relationOf(row);
      if (within(relation.created_at)) {
        (relation.revision === 1 ? result.relations_added : result.relations_revised).push(relation);
      }
      const ended = relation.invalidated_known_at;
      if (within(ended) && epochMicros(relation.created_at) <= epochMicros(ended!)) {
        const key = JSON.stringify([relation.id, epochMicros(ended!)]);
        const previous = retired.get(key);
        if (!previous || previous.revision < relation.revision) retired.set(key, relation);
      }
      const own = ownCertifications(relation);
      if (own.some((c) => within(c.at))) result.relations_certified.push(relation);
      if (own.some((c) => within(c.until))) result.relations_uncertified.push(relation);
    }
  }
  result.relations_retired = [...retired.values()].sort(
    (a, b) => comparePy(a.id, b.id) || epochMicros(a.invalidated_known_at!) - epochMicros(b.invalidated_known_at!),
  );
}

/**
 * Read the history stored in the known-time window (since, until], one list per kind and change.
 *
 * @param runner (GraphPrimitives): the graph reader.
 * @param ns (string): the namespace.
 * @param since (Date): exclusive known-time lower bound.
 * @param until (Date): inclusive known-time upper bound.
 * @return (GraphDiff): changes in id and revision order.
 */
export async function graphDiff(runner: GraphPrimitives, ns: string, since: Date, until: Date): Promise<GraphDiff> {
  const result: GraphDiff = {
    since,
    until,
    relations_added: [],
    relations_retired: [],
    relations_revised: [],
    entities_created: [],
    relations_certified: [],
    relations_uncertified: [],
    preferences_added: [],
    preferences_revised: [],
    decisions_created: [],
    decisions_updated: [],
    entities_merged: [],
    entities_unmerged: [],
    source_versions_added: [],
    limitations: ["Deletes and entity edits are not visible."],
  };
  const within = (stamp: Date | null): boolean =>
    stamp !== null && epochMicros(since) < epochMicros(stamp) && epochMicros(stamp) <= epochMicros(until);
  await relations(runner, ns, within, result);
  for await (const page of nodes(runner, ns, L_PROFILE)) {
    const from = page.map((row) => row.id as string);
    for (const row of await edgesAt(runner, ns, { from_label: L_PROFILE, to_label: L_ENTITY }, "from_in", from)) {
      const preference = preferenceOf(row);
      if (within(preference.created_at)) {
        (preference.revision === 1 ? result.preferences_added : result.preferences_revised).push(preference);
      }
    }
  }
  for await (const page of nodes(runner, ns, L_TRACE)) {
    const rows = page.filter((row) => within(fromIso(row.created_at)) || within(fromIso(row.updated_at)));
    for (const trace of await decodeTraces(runner, ns, rows)) {
      if (within(trace.created_at)) result.decisions_created.push(trace);
      if (epochMicros(trace.updated_at) > epochMicros(trace.created_at) && within(trace.updated_at)) {
        result.decisions_updated.push(trace);
      }
    }
  }
  for await (const page of nodes(runner, ns, L_MERGE)) {
    const rows = page.filter((row) => within(fromIso(row.created_at)) || within(fromIso(row.reverted_at)));
    for (const record of await decodeMerges(runner, ns, rows)) {
      if (within(record.created_at)) result.entities_merged.push(record);
      if (within(record.reverted_at)) result.entities_unmerged.push(record);
    }
  }
  for await (const page of nodes(runner, ns, L_SOURCE_VERSION)) {
    result.source_versions_added.push(...page.map(decodeSourceVersion).filter((v) => within(v.created_at)));
  }
  for (const versions of [
    result.relations_added,
    result.relations_revised,
    result.relations_certified,
    result.relations_uncertified,
    result.preferences_added,
    result.preferences_revised,
  ]) {
    versions.sort(order);
  }
  result.entities_created.sort((a, b) => comparePy(a.id, b.id));
  return result;
}

/**
 * The entities a decision trace names: its actor, outcome, alternatives, and the endpoints of its steps.
 *
 * @param trace (DecisionTrace): the decision trace.
 * @return (Set<string | null>): the entity ids, with null for an unset actor or outcome.
 */
function decisionEntities(trace: DecisionTrace): Set<string | null> {
  const steps = trace.steps.flatMap((step) => [step.from_entity, step.to_entity]);
  return new Set([trace.actor_entity, trace.outcome_entity, ...trace.alternative_entities, ...steps]);
}

/**
 * Keep only the changes in a diff that involve one entity, dropping source versions, which name no entity.
 *
 * @param result (GraphDiff): the diff of the whole namespace, filtered in place.
 * @param entityId (string): the canonical entity id.
 * @return (GraphDiff): the same diff, holding only the entity's own creation and the relations, preferences, decisions, and merges that name it.
 */
export function aboutEntity(result: GraphDiff, entityId: string): GraphDiff {
  const relation = (r: Relation) => r.from_entity === entityId || r.to_entity === entityId;
  const preference = (p: GraphDiff["preferences_added"][number]) =>
    [p.subject_entity, p.value_entity, p.about_entity].includes(entityId);
  const merge = (m: GraphDiff["entities_merged"][number]) => m.survivor_id === entityId || m.absorbed_id === entityId;
  result.entities_created = result.entities_created.filter((e) => e.id === entityId);
  result.relations_added = result.relations_added.filter(relation);
  result.relations_retired = result.relations_retired.filter(relation);
  result.relations_revised = result.relations_revised.filter(relation);
  result.relations_certified = result.relations_certified.filter(relation);
  result.relations_uncertified = result.relations_uncertified.filter(relation);
  result.preferences_added = result.preferences_added.filter(preference);
  result.preferences_revised = result.preferences_revised.filter(preference);
  result.decisions_created = result.decisions_created.filter((d) => decisionEntities(d).has(entityId));
  result.decisions_updated = result.decisions_updated.filter((d) => decisionEntities(d).has(entityId));
  result.entities_merged = result.entities_merged.filter(merge);
  result.entities_unmerged = result.entities_unmerged.filter(merge);
  result.source_versions_added = [];
  return result;
}

/**
 * The changes of a diff as one list of events, at the known time that put each in the window.
 *
 * @param diff (GraphDiff): the diff, whole or scoped to one entity.
 * @return (TimelineEvent[]): one event per list entry, ordered by time, then by TIMELINE_CHANGES, id, and revision.
 */
export function diffTimeline(diff: GraphDiff): TimelineEvent[] {
  const within = (stamp: Date | null): boolean =>
    stamp !== null && epochMicros(diff.since) < epochMicros(stamp) && epochMicros(stamp) <= epochMicros(diff.until);
  const first = (stamps: Array<Date | null>): Date | null =>
    stamps.filter(within).reduce<Date | null>((a, b) => (a === null || epochMicros(b!) < epochMicros(a) ? b : a), null);
  const timed = <T extends TimelineEvent["record"]>(records: T[], at: (record: T) => Date | null) =>
    records.map((record) => ({ at: at(record)!, record }));
  const when: Record<TimelineChange, Array<Omit<TimelineEvent, "change">>> = {
    entity_created: timed(diff.entities_created, (e) => e.created_at),
    relation_added: timed(diff.relations_added, (r) => r.created_at),
    relation_revised: timed(diff.relations_revised, (r) => r.created_at),
    relation_retired: timed(diff.relations_retired, (r) => r.invalidated_known_at),
    relation_certified: timed(diff.relations_certified, (r) => first(ownCertifications(r).map((c) => c.at))),
    relation_uncertified: timed(diff.relations_uncertified, (r) => first(ownCertifications(r).map((c) => c.until))),
    preference_added: timed(diff.preferences_added, (p) => p.created_at),
    preference_revised: timed(diff.preferences_revised, (p) => p.created_at),
    decision_created: timed(diff.decisions_created, (d) => d.created_at),
    decision_updated: timed(diff.decisions_updated, (d) => d.updated_at),
    entity_merged: timed(diff.entities_merged, (m) => m.created_at),
    entity_unmerged: timed(diff.entities_unmerged, (m) => m.reverted_at),
    source_version_added: timed(diff.source_versions_added, (v) => v.created_at),
  };
  const revision = (e: TimelineEvent): number => ("revision" in e.record ? e.record.revision : 0);
  return TIMELINE_CHANGES.flatMap((change) => when[change].map((e) => ({ ...e, change }))).sort(
    (a, b) =>
      epochMicros(a.at) - epochMicros(b.at) ||
      TIMELINE_CHANGES.indexOf(a.change) - TIMELINE_CHANGES.indexOf(b.change) ||
      comparePy(a.record.id, b.record.id) ||
      revision(a) - revision(b),
  );
}
