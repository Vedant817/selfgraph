import { comparePy } from "./internal/py.js";
import type { Entity, NeighborsResult, PathResult, Relation } from "./models.js";

export const DIAGRAM_FORMATS = ["json", "mermaid", "dot"] as const;
export type DiagramFormat = (typeof DIAGRAM_FORMATS)[number];
// biome-ignore lint/suspicious/noControlCharactersInRegex: Mermaid labels write control characters as entity codes
const MERMAID_UNSAFE = /["#&<>()[\]{}|`\x00-\x1f\x7f\u2028\u2029]/g;
const DOT_UNSAFE = /[\\"\n\r]/g;
const DOT_CODES: Record<string, string> = { "\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r" };
const MERMAID_MARKS = { start: "stroke-width:3px", finish: "stroke-width:3px,stroke-dasharray:5 5" } as const;
const DOT_MARKS = { start: "style=bold", finish: "peripheries=2" } as const;
type Mark = keyof typeof MERMAID_MARKS;

/**
 * The entities, their safe node ids, the relations, and the marked ends of a walk, all in id order.
 *
 * @param result (NeighborsResult | PathResult): the walk.
 * @return ({ entities: Entity[]; names: Map<string, string>; edges: Relation[]; ends: [Mark, string][] }): the
 *   entities by id, each entity id's node id (n0, n1, ...), the relations between them by id, and each end's mark
 *   and entity id.
 */
function walked(result: NeighborsResult | PathResult): {
  entities: Entity[];
  names: Map<string, string>;
  edges: Relation[];
  ends: [Mark, string][];
} {
  const near = "neighbors" in result;
  const all = near
    ? [result.start, ...result.neighbors.map((n) => n.entity)]
    : [result.start, result.end, ...result.steps.map((s) => s.entity)];
  const relations = near ? result.relations : result.steps.map((s) => s.relation);
  const ends: [Mark, string][] = near
    ? [["start", result.start.id]]
    : [
        ["start", result.start.id],
        ["finish", result.end.id],
      ];
  const byId = new Map([...all].sort((a, b) => comparePy(a.id, b.id)).map((e) => [e.id, e]));
  const names = new Map([...byId.keys()].map((id, i) => [id, `n${i}`]));
  const edges = new Map(
    relations.filter((r) => names.has(r.from_entity) && names.has(r.to_entity)).map((r) => [r.id, r]),
  );
  const sorted = [...edges.values()].sort((a, b) => comparePy(a.id, b.id));
  return { entities: [...byId.values()], names, edges: sorted, ends };
}

/**
 * Escape text for a quoted Mermaid label, writing each special character as its #code; entity.
 *
 * @param text (string): the text.
 * @return (string): the escaped text.
 */
const mermaid = (text: string): string => text.replace(MERMAID_UNSAFE, (c) => `#${c.codePointAt(0)};`);

/**
 * Escape text for a quoted DOT string with backslashes.
 *
 * @param text (string): the text.
 * @return (string): the escaped text.
 */
const dot = (text: string): string => text.replace(DOT_UNSAFE, (c) => DOT_CODES[c]!);

/**
 * Render a neighbors or path result as a Mermaid flowchart, nodes and edges in id order, the ends marked.
 *
 * @param result (NeighborsResult | PathResult): the walk, from graph.neighbors or graph.findPath.
 * @return (string): the flowchart text.
 */
export function neighborsMermaid(result: NeighborsResult | PathResult): string {
  const { entities, names, edges, ends } = walked(result);
  return [
    "flowchart LR",
    ...entities.map((e) => `    ${names.get(e.id)}["${mermaid(e.name)} (${mermaid(e.type)})"]`),
    ...edges.map((r) => `    ${names.get(r.from_entity)} -->|"${mermaid(r.type)}"| ${names.get(r.to_entity)}`),
    ...ends.flatMap(([mark, id]) => [
      `    classDef ${mark} ${MERMAID_MARKS[mark]}`,
      `    class ${names.get(id)} ${mark}`,
    ]),
  ].join("\n");
}

/**
 * Render a neighbors or path result as a Graphviz DOT digraph, nodes and edges in id order, the ends marked.
 *
 * @param result (NeighborsResult | PathResult): the walk, from graph.neighbors or graph.findPath.
 * @return (string): the digraph text.
 */
export function neighborsDot(result: NeighborsResult | PathResult): string {
  const { entities, names, edges, ends } = walked(result);
  const node = (e: Entity) => {
    const attrs = ends.filter(([, id]) => id === e.id).map(([mark]) => `, ${DOT_MARKS[mark]}`);
    return `    "${names.get(e.id)}" [label="${dot(e.name)} (${dot(e.type)})"${attrs.join("")}];`;
  };
  return [
    "digraph {",
    ...entities.map(node),
    ...edges.map((r) => `    "${names.get(r.from_entity)}" -> "${names.get(r.to_entity)}" [label="${dot(r.type)}"];`),
    "}",
  ].join("\n");
}
