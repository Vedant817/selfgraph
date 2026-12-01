from __future__ import annotations

import re

from .models import Entity, NeighborsResult, PathResult, Relation

DIAGRAM_FORMATS = ("json", "mermaid", "dot")
_MERMAID_UNSAFE = re.compile(r'["#&<>()\[\]{}|`\x00-\x1f\x7f\u2028\u2029]')
_DOT_UNSAFE = re.compile(r'[\\"\n\r]')
_DOT_CODES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r"}
_MERMAID_MARKS = {"start": "stroke-width:3px", "finish": "stroke-width:3px,stroke-dasharray:5 5"}
_DOT_MARKS = {"start": "style=bold", "finish": "peripheries=2"}


def _walked(
    result: NeighborsResult | PathResult,
) -> tuple[list[Entity], dict[str, str], list[Relation], list[tuple[str, str]]]:
    """The entities, their safe node ids, the relations, and the marked ends of a walk, all in id order.

    @param result (NeighborsResult | PathResult): the walk.
    @return (tuple[list[Entity], dict[str, str], list[Relation], list[tuple[str, str]]]): the entities by id, each
        entity id's node id (n0, n1, ...), the relations between them by id, and each end's mark and entity id.
    """
    if isinstance(result, NeighborsResult):
        entities = [result.start, *(n.entity for n in result.neighbors)]
        relations = result.relations
        ends = [("start", result.start.id)]
    else:
        entities = [result.start, result.end, *(s.entity for s in result.steps)]
        relations = [s.relation for s in result.steps]
        ends = [("start", result.start.id), ("finish", result.end.id)]
    by_id = {e.id: e for e in sorted(entities, key=lambda e: e.id)}
    names = {eid: f"n{i}" for i, eid in enumerate(by_id)}
    edges = {r.id: r for r in relations if r.from_entity in names and r.to_entity in names}
    return list(by_id.values()), names, [edges[rid] for rid in sorted(edges)], ends


def _mermaid(text: str) -> str:
    """Escape text for a quoted Mermaid label, writing each special character as its #code; entity.

    @param text (str): the text.
    @return (str): the escaped text.
    """
    return _MERMAID_UNSAFE.sub(lambda m: f"#{ord(m.group())};", text)


def _dot(text: str) -> str:
    """Escape text for a quoted DOT string with backslashes.

    @param text (str): the text.
    @return (str): the escaped text.
    """
    return _DOT_UNSAFE.sub(lambda m: _DOT_CODES[m.group()], text)


def neighbors_mermaid(result: NeighborsResult | PathResult) -> str:
    """Render a neighbors or path result as a Mermaid flowchart, nodes and edges in id order, the ends marked.

    @param result (NeighborsResult | PathResult): the walk, from graph.neighbors or graph.find_path.
    @return (str): the flowchart text.
    """
    entities, names, edges, ends = _walked(result)
    lines = ["flowchart LR"]
    lines += [f'    {names[e.id]}["{_mermaid(e.name)} ({_mermaid(e.type)})"]' for e in entities]
    lines += [f'    {names[r.from_entity]} -->|"{_mermaid(r.type)}"| {names[r.to_entity]}' for r in edges]
    for mark, eid in ends:
        lines += [f"    classDef {mark} {_MERMAID_MARKS[mark]}", f"    class {names[eid]} {mark}"]
    return "\n".join(lines)


def neighbors_dot(result: NeighborsResult | PathResult) -> str:
    """Render a neighbors or path result as a Graphviz DOT digraph, nodes and edges in id order, the ends marked.

    @param result (NeighborsResult | PathResult): the walk, from graph.neighbors or graph.find_path.
    @return (str): the digraph text.
    """
    entities, names, edges, ends = _walked(result)
    lines = ["digraph {"]
    for e in entities:
        attrs = "".join(f", {_DOT_MARKS[mark]}" for mark, eid in ends if eid == e.id)
        lines.append(f'    "{names[e.id]}" [label="{_dot(e.name)} ({_dot(e.type)})"{attrs}];')
    lines += [f'    "{names[r.from_entity]}" -> "{names[r.to_entity]}" [label="{_dot(r.type)}"];' for r in edges]
    lines.append("}")
    return "\n".join(lines)
