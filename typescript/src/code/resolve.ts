import { comparePy, cpLen, PY_WS_CLASS, pyStrip } from "../internal/py.js";
import { type ModuleSpec, type ResolveSpec, tables } from "./languages.js";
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

type Mod = [File, string, File[]];
type Held = [File, Binding[]];
type Value = ["sym", Sym] | ["mod", Mod] | ["var", Held];
type Found = ["sym", Sym, string] | ["mod", Mod, string] | ["var", Held, string];
type Entry = ["sym", Sym] | ["import", Binding] | ["var", Binding];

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

/**
 * Collapse "." and ".." segments of a slash-separated path.
 *
 * @param path (string): the path.
 * @return (string): the normalized path, "" for the root itself.
 */
function norm(path: string): string {
  const parts: string[] = [];
  for (const part of path.split("/")) {
    if (part === "" || part === ".") continue;
    if (part === ".." && parts.length && parts[parts.length - 1] !== "..") parts.pop();
    else parts.push(part);
  }
  return parts.join("/");
}

/**
 * The directory part of a slash-separated path.
 *
 * @param path (string): the path.
 * @return (string): everything before the last slash, or "".
 */
function dirname(path: string): string {
  const slash = path.lastIndexOf("/");
  return slash < 0 ? "" : path.slice(0, slash);
}

/**
 * A path without its last extension.
 *
 * @param path (string): the path.
 * @return (string): the path without the extension of its last segment.
 */
function stem(path: string): string {
  const base = path.slice(path.lastIndexOf("/") + 1);
  const dot = base.lastIndexOf(".");
  if (dot <= 0 || /^\.+$/.test(base.slice(0, dot))) return path;
  return path.slice(0, path.length - base.length + dot);
}

/**
 * Split text at the first or last occurrence of a separator.
 *
 * @param text (string): the text.
 * @param sep (string): the separator.
 * @param last (boolean): split at the last occurrence.
 * @return ([string, string, string]): the part before, the separator or "", and the part after.
 */
function partition(text: string, sep: string, last = false): [string, string, string] {
  const at = last ? text.lastIndexOf(sep) : text.indexOf(sep);
  if (at < 0) return last ? ["", "", text] : [text, "", ""];
  return [text.slice(0, at), sep, text.slice(at + sep.length)];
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
  readonly stars: Binding[] = [];

  constructor(
    readonly start: number,
    readonly end: number,
  ) {}
}

class File {
  readonly sid: string;
  readonly root: number;
  readonly path: string;
  readonly dir: string;
  readonly r: ResolveSpec;
  readonly m: ModuleSpec;
  readonly syms: Sym[];
  readonly scopes: Scope[];
  readonly scopeStarts: number[];
  readonly top: Scope;

  constructor(readonly model: FileModel) {
    const source = model.source;
    this.sid = source.source_id;
    this.root = source.root;
    this.path = source.path;
    this.dir = dirname(source.path);
    this.r = tables(source.language).resolve ?? {};
    this.m = this.r.modules ?? {};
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

/**
 * Report whether two resolved values are the same, the way the Python port compares its tuples.
 *
 * @param a (Value): one value.
 * @param b (Value): the other.
 * @return (boolean): true when they hold the same thing.
 */
function same(a: Value, b: Value): boolean {
  if (a[0] !== b[0]) return false;
  if (a[0] === "mod") {
    const [x, y] = [a[1], b[1] as Mod];
    return x[0] === y[0] && x[1] === y[1] && x[2].length === y[2].length && x[2].every((f, i) => f === y[2][i]);
  }
  if (a[0] === "var") {
    const [x, y] = [a[1], b[1] as Held];
    return x[0] === y[0] && x[1].length === y[1].length && x[1].every((v, i) => v === y[1][i]);
  }
  return a[1] === b[1];
}

class Resolver {
  readonly roots: string[];
  readonly files: File[];
  readonly byPath = new Map<string, File>();
  readonly cache = new Map<string, unknown>();
  readonly active = new Set<string>();

  constructor(project: ProjectModel) {
    this.roots = project.roots;
    this.files = [...project.files]
      .sort((a, b) => comparePy(a.source.source_id, b.source.source_id))
      .map((m) => new File(m));
    for (const f of this.files) this.byPath.set(`${f.root}\0${f.path}`, f);
    for (const f of this.files) this.index(f);
  }

  /**
   * Bind a file's declarations, variables, and imports in the scopes that hold them.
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
      const scope = this.scopeAt(f, b.span.start);
      if (b.kind === "var" || b.kind === "loop" || b.kind === "enter") add(scope, b.name, ["var", b]);
      else if (b.kind === "import") add(scope, this.local(f, b), ["import", b]);
      else if (b.kind === "star") scope.stars.push(b);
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
   * The name an import binds when the query names none: its member, or the first or last module segment.
   *
   * @param f (File): the file.
   * @param b (Binding): the import binding.
   * @return (string): the local name.
   */
  local(f: File, b: Binding): string {
    if (b.name) return b.name;
    const [module, , member] = partition(b.value, "#");
    if (member) return member;
    const parts = module.split(f.m.separator ?? "/").filter((p) => p !== "" && p !== "." && p !== "..");
    if (!parts.length) return "";
    return f.m.local === "first" ? parts[0]! : parts[parts.length - 1]!;
  }

  /**
   * Find what a plain name means at an offset, innermost scope first, through the imports that bind it.
   *
   * @param f (File): the file.
   * @param offset (number): where the name is used.
   * @param name (string): the name.
   * @return (Found | null): the kind, what it names, and how it was bound ("scope" or "import").
   */
  lookup(f: File, offset: number, name: string): Found | null {
    let scope: Scope | null = this.scopeAt(f, offset);
    const start = scope;
    while (scope !== null) {
      const hidden = scope !== start && scope.decl !== null && TYPE_KINDS.has(scope.decl.kind);
      const entries = hidden && f.r.private_class_scope ? [] : (scope.names.get(name) ?? []);
      for (const [kind, value] of entries) if (kind === "sym") return ["sym", value, "scope"];
      for (const [kind, value] of entries) {
        if (kind !== "import") continue;
        const found = this.importOf(f, value);
        if (found !== null) return [...found, "import"] as Found;
      }
      const held = entries.filter((entry) => entry[0] === "var").map(([, value]) => value as Binding);
      if (held.length) return ["var", [f, held], "scope"];
      for (const star of scope.stars) {
        const found = this.member(this.importOf(f, star), name);
        if (found !== null && found[0] !== "mod") return [...found, "import"] as Found;
      }
      scope = scope.parent;
    }
    return null;
  }

  /**
   * Resolve an import binding to the declaration, variable, or module it names.
   *
   * @param f (File): the importing file.
   * @param b (Binding): the binding.
   * @return (Value | null): what it names, or null.
   */
  importOf(f: File, b: Binding): Value | null {
    const key = `import\0${f.sid}\0${b.span.start}\0${b.value}`;
    if (this.cache.has(key)) return this.cache.get(key) as Value | null;
    if (this.active.has(key)) return null;
    this.active.add(key);
    let [module, , member] = partition(b.value, "#");
    const sep = f.m.separator ?? "/";
    if (!member && !b.name && f.m.local === "first") module = module.split(sep)[0]!;
    let result = this.module(f, module);
    if (member) {
      result = this.member(result, member) ?? this.module(f, this.join(f, module, member));
    } else if (result === null && pyStrip(module, sep).includes(sep)) {
      const [parent, , last] = partition(module, sep, true);
      result = this.member(this.module(f, parent), last);
    }
    this.active.delete(key);
    this.cache.set(key, result);
    return result;
  }

  /**
   * The name of a submodule.
   *
   * @param f (File): the file the module name is written in.
   * @param module (string): the module name.
   * @param name (string): the submodule's name.
   * @return (string): the joined name.
   */
  join(f: File, module: string, name: string): string {
    return module.endsWith(".") ? module + name : module + (f.m.separator ?? "/") + name;
  }

  /**
   * A module, as the files a module name or path stands for from a file.
   *
   * @param f (File): the file the name is written in.
   * @param text (string): the module name or path.
   * @return (Value | null): ["mod", [file, text, files]], or null when it is outside the roots.
   */
  module(f: File, text: string): Value | null {
    const files = this.filesOf(f, text, false);
    return files.length ? ["mod", [f, text, files]] : null;
  }

  /**
   * Find a name inside a module: what its top level binds, or a submodule.
   *
   * @param target (Value | null): the module, or null.
   * @param name (string): the name.
   * @return (Value | null): what it names, or null when absent or ambiguous.
   */
  member(target: Value | null, name: string): Value | null {
    if (target === null || target[0] !== "mod") return null;
    const [origin, text, files] = target[1];
    const found: Value[] = [];
    for (const m of files) {
      let hit: Value | null;
      if (name === "default") {
        const exported = m.model.bindings.filter((b) => b.kind === "default").map((b) => b.name);
        hit = exported.length ? this.top(m, exported[0]!) : null;
      } else {
        hit = this.top(m, name);
      }
      if (hit !== null && !found.some((other) => same(other, hit))) found.push(hit);
    }
    if (!found.length) return this.module(origin, this.join(origin, text, name));
    return found.length === 1 ? found[0]! : null;
  }

  /**
   * What a file's top level binds under a name, including what it imports or re-exports.
   *
   * @param m (File): the file.
   * @param name (string): the name.
   * @return (Value | null): the binding, or null.
   */
  top(m: File, name: string): Value | null {
    const entries = m.top.names.get(name) ?? [];
    for (const [kind, value] of entries) if (kind === "sym") return ["sym", value];
    for (const [kind, value] of entries) if (kind === "import") return this.importOf(m, value);
    const held = entries.filter(([kind]) => kind === "var").map(([, value]) => value as Binding);
    if (held.length) return ["var", [m, held]];
    for (const star of m.top.stars) {
      const hit = this.member(this.importOf(m, star), name);
      if (hit !== null && hit[0] !== "mod") return hit;
    }
    return null;
  }

  /**
   * The indexed files a module name or path stands for, through the language's module table.
   *
   * @param f (File): the file it is written in.
   * @param text (string): the module name or path.
   * @param relative (boolean): whether the parser marked it relative to the file.
   * @return (File[]): the files, empty when it names nothing inside the roots.
   */
  filesOf(f: File, text: string, relative: boolean): File[] {
    const key = `files\0${f.sid}\0${text}\0${relative}`;
    if (this.cache.has(key)) return this.cache.get(key) as File[];
    const m = f.m;
    const sep = m.separator ?? "/";
    const search = m.search ?? [];
    let bases: [number, string][] = [];
    let path = text;
    if (m.relative === "dots" && text.startsWith(".")) {
      const dots = text.length - text.replace(/^\.+/, "").length;
      const parts = f.dir ? f.dir.split("/") : [];
      bases = [[f.root, parts.slice(0, Math.max(0, parts.length - dots + 1)).join("/")]];
      path = text.slice(dots).split(sep).join("/");
    } else if (relative || text.startsWith("./") || text.startsWith("../")) {
      bases = [[f.root, f.dir]];
    } else if (Object.keys(m).length) {
      let segs = sep !== "/" ? text.split(sep).filter((s) => s) : [text];
      const anchors = m.anchors ?? {};
      const anchor = segs.length && Object.hasOwn(anchors, segs[0]!) ? anchors[segs[0]!]! : null;
      if (anchor !== null) {
        bases = [[f.root, this.anchor(f, anchor)]];
        segs = segs.slice(1);
      }
      path = segs.join("/");
      for (const where of anchor === null ? search : []) {
        if (where === "ancestors") {
          const parts = f.dir ? f.dir.split("/") : [];
          for (let i = parts.length; i >= 0; i--) bases.push([f.root, parts.slice(0, i).join("/")]);
        } else {
          const places: Record<string, string> = { file: f.dir, root: "", lib: "lib" };
          bases.push([f.root, Object.hasOwn(places, where) ? places[where]! : this.anchor(f, where)]);
        }
      }
      if (search.includes("root")) {
        for (let i = 0; i < this.roots.length; i++) if (i !== f.root) bases.push([i, ""]);
      }
    }
    let out: File[] = [];
    for (const [root, base] of bases) {
      const full = norm(`${base}/${path}`);
      if (full.startsWith("..")) continue;
      if (m.directory) {
        out = this.files.filter((o) => o.root === root && o.dir === full && o.r === f.r);
      } else {
        const suffixes = m.suffixes ?? [""];
        let names = suffixes.map((s) => full + s);
        if (m.compiled && new RegExp(m.compiled).test(full)) {
          const base = full.replace(new RegExp(m.compiled), "");
          names = [...suffixes.filter((s) => s && !s.includes("/")).map((s) => base + s), ...names];
        }
        out = names
          .filter((n) => this.byPath.has(`${root}\0${n}`))
          .slice(0, 1)
          .map((n) => this.byPath.get(`${root}\0${n}`)!);
      }
      if (out.length) break;
    }
    this.cache.set(key, out);
    return out;
  }

  /**
   * The directory a leading path segment such as crate, self, or super stands for.
   *
   * @param f (File): the file.
   * @param anchor (string): "crate", "module", or "parent".
   * @return (string): the directory relative to the root.
   */
  anchor(f: File, anchor: string): string {
    const base = f.path.slice(f.path.lastIndexOf("/") + 1);
    const module = (f.m.index ?? []).includes(base) ? f.dir : stem(f.path);
    if (anchor === "module") return module;
    if (anchor === "parent") return dirname(module);
    const parts = f.dir ? f.dir.split("/") : [];
    for (let i = parts.length; i >= 0; i--) {
      const dir = parts.slice(0, i).join("/");
      if ((f.m.markers ?? []).some((marker) => this.byPath.has(`${f.root}\0${dir ? `${dir}/${marker}` : marker}`))) {
        return dir;
      }
    }
    return "";
  }

  /**
   * Resolve a callee to the declaration it calls, or refuse when its scopes and imports do not determine it.
   *
   * @param f (File): the file.
   * @param offset (number): where the call is.
   * @param callee (string): the callee as written.
   * @return ([Sym, string] | null): the target and how it was found ("scope" or "import").
   */
  resolveCall(f: File, offset: number, callee: string): [Sym, string] | null {
    if (!IDENT.test(callee)) return null;
    const found = this.lookup(f, offset, callee);
    return found !== null && found[0] === "sym" ? [found[1], found[2]] : null;
  }

  /**
   * Resolve every import and call of the project.
   *
   * @return (ResolvedEdge[]): the edges, file by file in path order, each in document order.
   */
  edges(): ResolvedEdge[] {
    const out: ResolvedEdge[] = [];
    for (const f of this.files) {
      const model = f.model;
      const reexports = new Set(model.bindings.filter((b) => b.kind === "reexport").map((b) => b.span.start));
      for (const ref of model.modules) {
        const targets = [...this.filesOf(f, ref.specifier, ref.relative)];
        for (const b of model.bindings) {
          if (b.kind !== "import" || b.span.start < ref.span.start || b.span.start >= ref.span.end) continue;
          const found = this.importOf(f, b);
          for (const target of found !== null && found[0] === "mod" ? found[1][2] : []) {
            if (!targets.includes(target)) targets.push(target);
          }
        }
        const type = reexports.has(ref.span.start) ? "REEXPORTS" : "IMPORTS";
        for (const target of targets) {
          if (target === f) continue;
          out.push({
            source_id: f.sid,
            from_id: model.id,
            type,
            to_id: target.model.id,
            span: ref.span,
            excerpt: ref.excerpt,
            resolution: "path",
          });
        }
      }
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
 * Resolve the imports and calls of a parsed project into edges between its entities.
 *
 * A module reference is linked to the indexed files it names, and a call only when lexical scopes and imports
 * determine its target; any other call stays a call site. Nothing is matched by a name's spelling alone.
 *
 * @param project (ProjectModel): the parsed project, with entity ids assigned.
 * @return (ResolvedEdge[]): the resolved edges, each attributed to the file whose text states it.
 */
export function resolve(project: ProjectModel): ResolvedEdge[] {
  return new Resolver(project).edges();
}
