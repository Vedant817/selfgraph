import { createRequire } from "node:module";
import type { Language, Node, Parser, Query } from "web-tree-sitter";
import { comparePy, PY_WS_CLASS, pyCollapseWs, pyStrip } from "../internal/py.js";
import { DATA, type DeclarationSpec, LANGUAGES, type LanguageSpec, tables } from "./languages.js";
import type { FileModel, SourceFile, Span } from "./model.js";

type TreeSitter = typeof import("web-tree-sitter");

const LIMITS = DATA.excerpts;
const METHOD_OWNERS = new Set(DATA.method_owners);
const NAME_TYPES = ["identifier", "simple_identifier", "type_identifier", "word", "object_reference"];
const DECLARATOR_NAMES = ["identifier", "field_identifier", "operator_name"];
const TRAILING_WS = new RegExp(`[${PY_WS_CLASS}]+$`, "u");
const RUNTIME = DATA.runtime.npm;

const requireFrom = createRequire(import.meta.url);
let runtime: Promise<TreeSitter> | null = null;
const grammars = new Map<string, Promise<[Language, Query]>>();

/**
 * Read a key that a language table defines itself, never one inherited from Object.prototype.
 *
 * @param table (Record<string, T> | undefined): the table.
 * @param key (string): the key.
 * @return (T | undefined): the value, or undefined when the table does not define the key.
 */
function own<T>(table: Record<string, T> | undefined, key: string): T | undefined {
  return table !== undefined && Object.hasOwn(table, key) ? table[key] : undefined;
}

/**
 * Report whether a language's grammar is installed: the tree-sitter runtime and the grammar's wasm file resolve.
 *
 * @param language (string): the language id.
 * @return (boolean): true when both resolve.
 */
export function available(language: string): boolean {
  const spec = LANGUAGES.get(language)?.grammar;
  if (!spec) return false;
  try {
    requireFrom.resolve(RUNTIME);
    requireFrom.resolve(`${spec.npm}/${spec.wasm}`);
    return true;
  } catch {
    return false;
  }
}

/**
 * Load a language's tree-sitter grammar and its declaration query once.
 *
 * @param language (string): the language id.
 * @return (Promise<[Language, Query]>): the grammar and the query that captures its declarations.
 */
function grammar(language: string): Promise<[Language, Query]> {
  let loading = grammars.get(language);
  if (loading === undefined) {
    loading = (async () => {
      runtime ??= import(/* webpackIgnore: true */ /* @vite-ignore */ RUNTIME).then(async (mod: TreeSitter) => {
        await mod.Parser.init();
        return mod;
      });
      const { Language, Query } = await runtime;
      const spec = LANGUAGES.get(language)!.grammar!;
      const lang = await Language.load(requireFrom.resolve(`${spec.npm}/${spec.wasm}`));
      const types = Object.keys(tables(language).declarations ?? {});
      const query = types.length ? `[${types.map((node) => `(${node})`).join(" ")}] @decl` : "";
      return [lang, new Query(lang, query)] as [Language, Query];
    })();
    grammars.set(language, loading);
  }
  return loading;
}

class Text {
  readonly lows: number[] | null;
  readonly lineStarts: number[];

  constructor(readonly text: string) {
    const lows: number[] = [];
    const starts: number[] = [0];
    for (let i = 0; i < text.length; i++) {
      const unit = text.charCodeAt(i);
      if (unit >= 0xdc00 && unit <= 0xdfff) lows.push(i);
      else if (unit === 10) starts.push(i + 1);
    }
    this.lows = lows.length ? lows : null;
    this.lineStarts = starts.map((index) => this.offset(index));
  }

  /**
   * Turn a UTF-16 index into a code point offset.
   *
   * @param index (number): the UTF-16 index.
   * @return (number): the code point offset.
   */
  offset(index: number): number {
    if (this.lows === null) return index;
    let lo = 0;
    let hi = this.lows.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.lows[mid]! < index) lo = mid + 1;
      else hi = mid;
    }
    return index - lo;
  }

  /**
   * The text a syntax node covers.
   *
   * @param node (Node): the node.
   * @return (string): its text.
   */
  node(node: Node): string {
    return this.text.slice(node.startIndex, node.endIndex);
  }

  /**
   * Where a syntax node sits, in code points and 1-based lines and columns.
   *
   * @param node (Node): the node.
   * @return (Span): its span.
   */
  span(node: Node): Span {
    const start = this.offset(node.startIndex);
    const end = this.offset(node.endIndex);
    const row = node.startPosition.row;
    const endRow = node.endPosition.row;
    return {
      start,
      end,
      line: row + 1,
      column: start - this.lineStarts[row]! + 1,
      end_line: endRow + 1,
      end_column: end - this.lineStarts[endRow]! + 1,
    };
  }
}

/**
 * The first n code points of a string.
 *
 * @param s (string): the string.
 * @param n (number): the most code points to keep.
 * @return (string): the leading code points.
 */
function head(s: string, n: number): string {
  if (s.length <= n) return s;
  let i = 0;
  for (let count = 0; i < s.length && count < n; count++) i += s.codePointAt(i)! > 0xffff ? 2 : 1;
  return s.slice(0, i);
}

/**
 * Collapse whitespace runs to one space, trim, and cut to a length in code points.
 *
 * @param text (string): the text.
 * @param limit (number): the most code points to keep.
 * @return (string): the cleaned text.
 */
function clean(text: string, limit: number): string {
  return head(pyStrip(pyCollapseWs(text, " ")), limit);
}

/**
 * The children of a node, without the null slots web-tree-sitter may report.
 *
 * @param node (Node): the parent node.
 * @return (Node[]): its children.
 */
function children(node: Node): Node[] {
  return node.children.filter((child): child is Node => child !== null);
}

/**
 * The named children of a node, without the null slots web-tree-sitter may report.
 *
 * @param node (Node): the parent node.
 * @return (Node[]): its named children.
 */
function namedChildren(node: Node): Node[] {
  return node.namedChildren.filter((child): child is Node => child !== null);
}

/**
 * The first named child of one of the given types.
 *
 * @param node (Node): the parent node.
 * @param types (readonly string[]): the node types.
 * @return (Node | null): the child, or null.
 */
function firstOf(node: Node, types: readonly string[]): Node | null {
  return namedChildren(node).find((child) => types.includes(child.type)) ?? null;
}

/**
 * Find the node that names a declaration: its name field, its declarator chain, or a leading identifier.
 *
 * @param node (Node): the declaration node.
 * @return (Node | null): the name node, or null.
 */
function identifier(node: Node): Node | null {
  const name = node.childForFieldName("name");
  if (name !== null) return name;
  let declarator = node.childForFieldName("declarator");
  while (declarator !== null) {
    if (DECLARATOR_NAMES.includes(declarator.type)) return declarator;
    if (declarator.type === "qualified_identifier") {
      let qualified = declarator.childForFieldName("name");
      while (qualified !== null && qualified.type === "qualified_identifier") {
        const inner = qualified.childForFieldName("name");
        if (inner === null) break;
        qualified = inner;
      }
      if (qualified !== null) return qualified;
    }
    declarator = declarator.childForFieldName("declarator");
  }
  return firstOf(node, NAME_TYPES);
}

/**
 * Decide whether a node declares something, returning its kind and the node that names it.
 *
 * @param t (LanguageSpec): the language tables.
 * @param node (Node): a captured node.
 * @return ([string, Node | null] | null): the kind and the name node, or null when the node declares nothing.
 */
function declaration(t: LanguageSpec, node: Node): [string, Node | null] | null {
  const spec: DeclarationSpec | undefined = own(t.declarations, node.type);
  if (spec === undefined) return null;
  if (typeof spec === "string") return [spec, identifier(node)];
  if (spec.requires !== undefined && node.childForFieldName(spec.requires) === null) return null;
  let kind: string | undefined = spec.kind;
  if (spec.field !== undefined) {
    const child = node.childForFieldName(spec.field);
    kind = own(spec.kinds, child !== null ? child.type : "") ?? kind;
  }
  for (const child of children(node)) {
    const token = child.isNamed ? undefined : own(spec.tokens, child.type);
    if (token !== undefined) {
      kind = token;
      break;
    }
  }
  if (kind === undefined) return null;
  let name: Node | null;
  if (spec.name !== undefined) name = node.childForFieldName(spec.name);
  else if (spec.name_types !== undefined) name = firstOf(node, spec.name_types);
  else name = identifier(node);
  return [kind, name];
}

/**
 * Parse one source file into its declarations, each with its qualified name, parent, span, and excerpts.
 *
 * @param source (SourceFile): the file, with its language and text.
 * @return (Promise<FileModel>): the parsed file; throws when the parser returns no tree.
 */
export async function parseFile(source: SourceFile): Promise<FileModel> {
  const [lang, query] = await grammar(source.language);
  const { Parser: ParserClass } = await runtime!;
  const t = tables(source.language);
  const text = new Text(source.text);
  const parser: Parser = new ParserClass();
  parser.setLanguage(lang);
  const tree = parser.parse(source.text);
  try {
    if (tree === null) throw new Error("the parser returned no tree");
    const model: FileModel = { source, lines: text.lineStarts.length, declarations: [] };
    const nodes = query
      .captures(tree.rootNode)
      .map((capture) => capture.node)
      .sort((a, b) => a.startIndex - b.startIndex || b.endIndex - a.endIndex || comparePy(a.type, b.type));
    const stack: [number, number][] = [];
    for (const node of nodes) {
      while (stack.length && stack[stack.length - 1]![1] <= node.startIndex) stack.pop();
      const parent = stack.length ? stack[stack.length - 1]![0] : null;
      const declared = declaration(t, node);
      if (declared === null || declared[1] === null) continue;
      let kind = declared[0];
      const name = clean(text.node(declared[1]), LIMITS.callee);
      if (!name) continue;
      const owner = parent !== null ? model.declarations[parent]! : null;
      if (kind === "function" && owner !== null && METHOD_OWNERS.has(owner.kind)) kind = "method";
      const body = text.node(node);
      model.declarations.push({
        kind,
        name,
        qualified: owner !== null ? `${owner.qualified}.${name}` : name,
        parent,
        span: text.span(node),
        signature: head(body.split("\n", 1)[0]!.replace(TRAILING_WS, ""), LIMITS.signature),
        excerpt: head(body, LIMITS.declaration),
      });
      stack.push([model.declarations.length - 1, node.endIndex]);
    }
    return model;
  } finally {
    tree?.delete();
    parser.delete();
  }
}
