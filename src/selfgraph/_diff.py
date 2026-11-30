from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

from . import _ops
from ._serde import (
    L_ENTITY,
    L_MERGE,
    L_PROFILE,
    L_SOURCE_VERSION,
    L_TRACE,
    aware,
    decode_entity,
    decode_source_version,
    from_iso,
)
from .models import TIMELINE_CHANGES, Certification, DecisionTrace, GraphDiff, Relation, TimelineEvent
from .resolution import decode_merges


def _nodes(runner: Any, ns: str, label: str) -> AsyncIterator[list[dict[str, Any]]]:
    """Page through every node of one label in id order.

    @param runner (Any): the graph runner.
    @param ns (str): the namespace.
    @param label (str): the node label.
    @return (AsyncIterator[list[dict[str, Any]]]): each non-empty page of node properties.
    """
    return _ops._keyset(lambda after, limit: runner.match_nodes(ns, label, order_by="id", id_gt=after, limit=limit))


def _own(relation: Relation) -> list[Certification]:
    """The certifications made on or after this relation version was written, not copied from an earlier version.

    @param relation (Relation): the relation version.
    @return (list[Certification]): its own certifications.
    """
    return [c for c in relation.certifications if aware(relation.created_at) <= aware(c.at)]


async def _relations(runner: Any, ns: str, within: Callable[[datetime | None], bool], result: GraphDiff) -> None:
    """Add the entities created and the relation versions written, retired, certified, or uncertified in the window.

    @param runner (Any): the graph runner.
    @param ns (str): the namespace.
    @param within (Callable[[datetime | None], bool]): whether a known time falls in the window.
    @param result (GraphDiff): the diff to fill.
    @return (None): nothing.
    """
    retired: dict[tuple[str, datetime], Relation] = {}
    async for page in _nodes(runner, ns, L_ENTITY):
        for row in page:
            entity = decode_entity(row)
            if within(entity.created_at):
                result.entities_created.append(entity)
        for row in await _ops._edges_into(runner, ns, L_ENTITY, L_ENTITY, "from_in", [row["id"] for row in page]):
            relation = _ops._relation_of(row)
            if within(relation.created_at):
                target = result.relations_added if relation.revision == 1 else result.relations_revised
                target.append(relation)
            ended = relation.invalidated_known_at
            if within(ended) and aware(relation.created_at) <= aware(ended):
                key = (relation.id, ended)
                previous = retired.get(key)
                if previous is None or previous.revision < relation.revision:
                    retired[key] = relation
            own = _own(relation)
            if any(within(c.at) for c in own):
                result.relations_certified.append(relation)
            if any(within(c.until) for c in own):
                result.relations_uncertified.append(relation)
    result.relations_retired = sorted(retired.values(), key=lambda r: (r.id, aware(r.invalidated_known_at)))


async def graph_diff(runner: Any, ns: str, since: datetime, until: datetime) -> GraphDiff:
    """Read the history stored in the known-time window (since, until], one list per kind and change.

    @param runner (Any): the graph runner.
    @param ns (str): the namespace.
    @param since (datetime): exclusive lower bound.
    @param until (datetime): inclusive upper bound.
    @return (GraphDiff): changes in deterministic id and revision order.
    """
    result = GraphDiff(since=since, until=until)

    def within(stamp: datetime | None) -> bool:
        return stamp is not None and since < aware(stamp) <= until

    await _relations(runner, ns, within, result)
    async for page in _nodes(runner, ns, L_PROFILE):
        for row in await _ops._edges_into(runner, ns, L_PROFILE, L_ENTITY, "from_in", [row["id"] for row in page]):
            preference = _ops._preference_of(row)
            if within(preference.created_at):
                target = result.preferences_added if preference.revision == 1 else result.preferences_revised
                target.append(preference)
    async for page in _nodes(runner, ns, L_TRACE):
        rows = [row for row in page if within(from_iso(row["created_at"])) or within(from_iso(row["updated_at"]))]
        for trace in await _ops.decode_traces(runner, ns, rows):
            if within(trace.created_at):
                result.decisions_created.append(trace)
            if trace.updated_at > trace.created_at and within(trace.updated_at):
                result.decisions_updated.append(trace)
    async for page in _nodes(runner, ns, L_MERGE):
        rows = [row for row in page if within(from_iso(row["created_at"])) or within(from_iso(row.get("reverted_at")))]
        for record in await decode_merges(runner, ns, rows):
            if within(record.created_at):
                result.entities_merged.append(record)
            if within(record.reverted_at):
                result.entities_unmerged.append(record)
    async for page in _nodes(runner, ns, L_SOURCE_VERSION):
        result.source_versions_added += [v for v in map(decode_source_version, page) if within(v.created_at)]
    for versions in (
        result.relations_added,
        result.relations_revised,
        result.relations_certified,
        result.relations_uncertified,
        result.preferences_added,
        result.preferences_revised,
    ):
        versions.sort(key=lambda v: (v.id, v.revision))
    result.entities_created.sort(key=lambda e: e.id)
    return result


def about_entity(result: GraphDiff, entity_id: str) -> GraphDiff:
    """Keep only the changes in a diff that involve one entity, dropping source versions, which name no entity.

    @param result (GraphDiff): the diff of the whole namespace, filtered in place.
    @param entity_id (str): the canonical entity id.
    @return (GraphDiff): the same diff, holding only the entity's own creation and the relations, preferences,
        decisions, and merges that name it.
    """
    result.entities_created = [e for e in result.entities_created if e.id == entity_id]
    for name in ("added", "retired", "revised", "certified", "uncertified"):
        key = f"relations_{name}"
        setattr(result, key, [r for r in getattr(result, key) if entity_id in (r.from_entity, r.to_entity)])
    for name in ("added", "revised"):
        key = f"preferences_{name}"
        named = [p for p in getattr(result, key) if entity_id in (p.subject_entity, p.value_entity, p.about_entity)]
        setattr(result, key, named)
    for name in ("created", "updated"):
        key = f"decisions_{name}"
        setattr(result, key, [d for d in getattr(result, key) if entity_id in _decision_entities(d)])
    for name in ("merged", "unmerged"):
        key = f"entities_{name}"
        setattr(result, key, [m for m in getattr(result, key) if entity_id in (m.survivor_id, m.absorbed_id)])
    result.source_versions_added = []
    return result


def _decision_entities(trace: DecisionTrace) -> set[str | None]:
    """The entities a decision trace names: its actor, outcome, alternatives, and the endpoints of its steps.

    @param trace (DecisionTrace): the decision trace.
    @return (set[str | None]): the entity ids, with None for an unset actor or outcome.
    """
    steps = {eid for step in trace.steps for eid in (step.from_entity, step.to_entity)}
    return {trace.actor_entity, trace.outcome_entity, *trace.alternative_entities, *steps}


def timeline(diff: GraphDiff) -> list[TimelineEvent]:
    """The changes of a diff as one list of events, at the known time that put each in the window.

    @param diff (GraphDiff): the diff, whole or scoped to one entity.
    @return (list[TimelineEvent]): one event per list entry, ordered by time, then by TIMELINE_CHANGES, id, and
        revision.
    """

    def first(stamps: Any) -> datetime | None:
        return min((aware(s) for s in stamps if s is not None and diff.since < aware(s) <= diff.until), default=None)

    def timed(records: list[Any], at: Callable[[Any], datetime | None]) -> list[tuple[datetime | None, Any]]:
        return [(at(record), record) for record in records]

    when = {
        "entity_created": timed(diff.entities_created, lambda e: e.created_at),
        "relation_added": timed(diff.relations_added, lambda r: r.created_at),
        "relation_revised": timed(diff.relations_revised, lambda r: r.created_at),
        "relation_retired": timed(diff.relations_retired, lambda r: r.invalidated_known_at),
        "relation_certified": timed(diff.relations_certified, lambda r: first(c.at for c in _own(r))),
        "relation_uncertified": timed(diff.relations_uncertified, lambda r: first(c.until for c in _own(r))),
        "preference_added": timed(diff.preferences_added, lambda p: p.created_at),
        "preference_revised": timed(diff.preferences_revised, lambda p: p.created_at),
        "decision_created": timed(diff.decisions_created, lambda d: d.created_at),
        "decision_updated": timed(diff.decisions_updated, lambda d: d.updated_at),
        "entity_merged": timed(diff.entities_merged, lambda m: m.created_at),
        "entity_unmerged": timed(diff.entities_unmerged, lambda m: m.reverted_at),
        "source_version_added": timed(diff.source_versions_added, lambda v: v.created_at),
    }
    rank = {change: i for i, change in enumerate(TIMELINE_CHANGES)}
    events = [
        TimelineEvent(at=at, change=change, record=record) for change in TIMELINE_CHANGES for at, record in when[change]
    ]
    events.sort(key=lambda e: (aware(e.at), rank[e.change], e.record.id, getattr(e.record, "revision", 0)))
    return events
