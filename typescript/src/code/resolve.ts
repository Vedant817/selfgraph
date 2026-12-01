import { comparePy, cpLen, PY_WS_CLASS, pyStrip } from "../internal/py.js";
import { type ResolveSpec, tables } from "./languages.js";
import type { Binding, Declaration, FileModel, ProjectModel, ResolvedEdge } from "./model.js";

const TYPE_KINDS = new Set(["class", "struct", "interface", "enum", "type"]);
const WS = "[ \\t\\n\\r\\f\\v]";
const IDENT = /^[$@#]?[A-Za-z_][A-Za-z0-9_$]*$/;
const TYPE = /^[A-Za-z_$][A-Za-z0-9_$]*(?:(?:\.|::|\\)[A-Za-z_$][A-Za-z0-9_$]*)*$/;
const WRAPPERS = new RegExp(
  `^(?:typing\\.)?(?:Optional|Box|Rc|Arc|RefCell|Option|Promise)${WS}*[[<]([\\s\\S]*)[\\]>]$`,
);
const ELEMS = new RegExp(
  "^(?:typing\\.)?(?:list|List|Sequence|Iterable|Iterator|set|Set|frozenset|Array|ReadonlyArray|Vec|" +
    `ArrayList|IEnumerable|IList|MutableList|Collection)${WS}*[[<]([\\s\\S]*)[\\]>]$`,
);
const TRAILING = new RegExp(`[${PY_WS_CLASS}]+$`, "u");
const NULLS = new Set(["None", "null", "undefined", "nil"]);

type Entry = ["sym", Sym] | ["var", Binding];
type Found = ["sym", Sym, string] | ["var", [File, Binding[]], string];

/**
 * Split on a one-character separator that is not nested in brackets.
 *
 * @param text (string): the text.
 * @param sep (string): the separator.
 * @return (string[]): the stripped parts.
 */
function splitTop(text: string, sep: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]!;
    if ("[<({".includes(ch)) depth += 1;
    else if ("]>)}".includes(ch)) depth -= 1;
    else if (ch === sep && depth === 0) {
      parts.push(pyStrip(text.slice(start, i)));
      start = i + 1;
    }
  }
  parts.push(pyStrip(text.slice(start)));
  return parts;
}

/**
 * Drop a prefix when the text starts with it.
 *
 * @param text (string): the text.
 * @param prefix (string): the prefix.
 * @return (string): the text without it.
 */
function dropPrefix(text: string, prefix: string): string {
  return text.startsWith(prefix) ? text.slice(prefix.length) : text;
}

/**
 * Reduce a written type to the class it names: "type:Name", or "elems:Name" for a collection of it.
 *
 * @param text (string): the type as written, with an optional leading ":" or "->".
 * @return (string): the descriptor, or "" when the text names no single type.
 */
export function cleanType(text: string): string {
  let t = pyStrip(text);
  for (let round = 0; round < 8; round++) {
    const before = t;
    t = pyStrip(dropPrefix(pyStrip(pyStrip(dropPrefix(dropPrefix(t, "->"), ":")), "&*?! "), "mut "));
    if (t.length >= 2 && `"'`.includes(t[0]!) && t[t.length - 1] === t[0]) t = t.slice(1, -1);
    const parts = splitTop(t, "|").filter((p) => !NULLS.has(p));
    t = parts.length === 1 ? parts[0]! : t;
    const found = WRAPPERS.exec(t);
    t = found ? pyStrip(found[1]!) : t;
    if (t === before) break;
  }
  let kind = "type";
  const found = ELEMS.exec(t);
  if (found) {
    kind = "elems";
    t = splitTop(found[1]!, ",")[0]!;
  } else if (t.endsWith("[]") || t.startsWith("[]")) {
    kind = "elems";
    t = pyStrip(t, "[]");
  }
  for (;;) {
    const stripped = t.replace(/<[^<>]*>|\[[^[\]]*\]/g, "");
    if (stripped === t) break;
    t = stripped;
  }
  t = pyStrip(t, "&* ");
  if (!TYPE.test(t) || ["var", "auto", "dynamic", "_"].includes(t)) return "";
  return `${kind}:${t}`;
}

class Sym {
  readonly id: string;
  readonly kind: string;
  readonly name: string;
  parent: Sym | null = null;

  constructor(readonly decl: Declaration) {
    this.id = decl.id;
    this.kind = decl.kind;
    this.name = decl.name;
  }
}

class Scope {
  parent: Scope | null = null;
  decl: Sym | null = null;
  readonly names = new Map<string, Entry[]>();

  constructor(
    readonly start: number,
    readonly end: number,
  ) {}
}

class File {
  readonly sid: string;
  readonly r: ResolveSpec;
  readonly syms: Sym[];
  readonly scopes: Scope[];
  readonly scopeStarts: number[];
  readonly top: Scope;

  constructor(readonly model: FileModel) {
    const source = model.source;
    this.sid = source.source_id;
    this.r = tables(source.language).resolve ?? {};
    this.syms = model.declarations.map((decl) => new Sym(decl));
    const whole = cpLen(source.text.replace(TRAILING, ""));
    const spans = new Map<string, [number, number]>([["0", [0, cpLen(source.text) + 1]]]);
    for (const [a, b] of model.scopes) if (a > 0 || b < whole) spans.set(`${a}:${b}`, [a, b]);
    this.scopes = [...spans.values()].sort((x, y) => x[0] - y[0] || y[1] - x[1]).map(([a, b]) => new Scope(a, b));
    this.scopeStarts = this.scopes.map((s) => s.start);
    const stack: Scope[] = [];
    for (const scope of this.scopes) {
      while (stack.length && stack[stack.length - 1]!.end < scope.end) stack.pop();
      scope.parent = stack.length ? stack[stack.length - 1]! : null;
      stack.push(scope);
    }
    this.top = this.scopes[0]!;
  }
}

/**
 * The innermost of nested spans that holds an offset.
 *
 * @param starts (number[]): the span starts, sorted.
 * @param items (T[]): the spans, in the same order.
 * @param offset (number): the offset.
 * @param up ((item: T) => [number, T | null]): returns a span's end and its enclosing span.
 * @return (T | null): the span, or null.
 */
function innermost<T>(starts: number[], items: T[], offset: number, up: (item: T) => [number, T | null]): T | null {
  let lo = 0;
  let hi = starts.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (starts[mid]! <= offset) lo = mid + 1;
    else hi = mid;
  }
  let current: T | null = lo > 0 ? (items[lo - 1] as T) : null;
  while (current !== null) {
    const [end, parent] = up(current);
    if (offset < end) return current;
    current = parent;
  }
  return null;
}

class Resolver {
  readonly files: File[];

  constructor(project: ProjectModel) {
    this.files = [...project.files]
      .sort((a, b) => comparePy(a.source.source_id, b.source.source_id))
      .map((m) => new File(m));
    for (const f of this.files) this.index(f);
  }

  /**
   * Bind a file's declarations and variables in the scopes that hold them.
   *
   * @param f (File): the file.
   * @return (void): nothing.
   */
  index(f: File): void {
    const spans = new Map(f.scopes.map((s) => [`${s.start}:${s.end}`, s]));
    const add = (scope: Scope, name: string, entry: Entry) =>
      scope.names.set(name, [...(scope.names.get(name) ?? []), entry]);
    for (const sym of f.syms) {
      const decl = sym.decl;
      sym.parent = decl.parent !== null ? f.syms[decl.parent]! : null;
      const own = spans.get(`${decl.span.start}:${decl.span.end}`);
      if (own !== undefined) own.decl = sym;
      if (decl.owner_type || (sym.kind === "method" && (sym.parent === null || !TYPE_KINDS.has(sym.parent.kind)))) {
        continue;
      }
      let scope = this.scopeAt(f, decl.span.start);
      while (scope.parent !== null && scope.start >= decl.span.start && scope.end <= decl.span.end) {
        scope = scope.parent;
      }
      add(scope, sym.name, ["sym", sym]);
    }
    for (const b of f.model.bindings) {
      if (b.kind === "var" || b.kind === "loop" || b.kind === "enter")
        add(this.scopeAt(f, b.span.start), b.name, ["var", b]);
    }
  }

  /**
   * The innermost scope of a file that holds an offset.
   *
   * @param f (File): the file.
   * @param offset (number): the character offset.
   * @return (Scope): the scope.
   */
  scopeAt(f: File, offset: number): Scope {
    return innermost(f.scopeStarts, f.scopes, offset, (s) => [s.end, s.parent]) ?? f.top;
  }

  /**
   * Find what a plain name means at an offset, innermost scope first.
   *
   * @param f (File): the file.
   * @param offset (number): where the name is used.
   * @param name (string): the name.
   * @return (Found | null): ["sym", declaration, "scope"] or ["var", [file, bindings], "scope"].
   */
  lookup(f: File, offset: number, name: string): Found | null {
    let scope: Scope | null = this.scopeAt(f, offset);
    const start = scope;
    while (scope !== null) {
      const hidden = scope !== start && scope.decl !== null && TYPE_KINDS.has(scope.decl.kind);
      const entries = hidden && f.r.private_class_scope ? [] : (scope.names.get(name) ?? []);
      for (const [kind, value] of entries) if (kind === "sym") return ["sym", value, "scope"];
      const held = entries.filter((entry) => entry[0] === "var").map(([, value]) => value as Binding);
      if (held.length) return ["var", [f, held], "scope"];
      scope = scope.parent;
    }
    return null;
  }

  /**
   * Resolve a callee to the declaration it calls, or refuse when its scopes do not determine it.
   *
   * @param f (File): the file.
   * @param offset (number): where the call is.
   * @param callee (string): the callee as written.
   * @return ([Sym, string] | null): the target and how it was found.
   */
  resolveCall(f: File, offset: number, callee: string): [Sym, string] | null {
    if (!IDENT.test(callee)) return null;
    const found = this.lookup(f, offset, callee);
    return found !== null && found[0] === "sym" ? [found[1], found[2]] : null;
  }

  /**
   * Resolve every call of the project.
   *
   * @return (ResolvedEdge[]): the edges, file by file in path order, each in document order.
   */
  edges(): ResolvedEdge[] {
    const out: ResolvedEdge[] = [];
    for (const f of this.files) {
      const model = f.model;
      for (const call of model.calls) {
        const found = this.resolveCall(f, call.span.start, call.callee);
        if (found === null || found[0].kind === "namespace") continue;
        const [target, how] = found;
        out.push({
          source_id: f.sid,
          from_id: call.caller !== null ? model.declarations[call.caller]!.id : model.id,
          type: TYPE_KINDS.has(target.kind) ? "CONSTRUCTS" : "CALLS",
          to_id: target.id,
          span: call.span,
          excerpt: call.excerpt,
          resolution: how,
        });
      }
    }
    return out;
  }
}

/**
 * Resolve the calls of a parsed project into edges between its entities.
 *
 * A call is linked only when lexical scopes determine its target; any other call stays a call site. Nothing is
 * matched by a name's spelling alone.
 *
 * @param project (ProjectModel): the parsed project, with entity ids assigned.
 * @return (ResolvedEdge[]): the resolved edges, each attributed to the file whose text states it.
 */
export function resolve(project: ProjectModel): ResolvedEdge[] {
  return new Resolver(project).edges();
}
