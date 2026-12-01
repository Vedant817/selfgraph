import type { GraphAccess } from "../access.js";
import { ValidationError } from "../errors.js";
import type { Insert } from "../insert.js";
import { comparePy, pyRepr } from "../internal/py.js";
import { L_ENTITY } from "../labels.js";
import {
  type CodeFile,
  type CodeIndexResult,
  type CodeLimits,
  type CodeNotice,
  type CodeSkip,
  Extraction,
  type InsertWarning,
  parseOrThrow,
} from "../models.js";
import * as ops from "../ops.js";
import { checkOptions, keyHint, keysOf, typeName } from "../validate.js";
import { assignIds, type FileFacts, fileFacts } from "./facts.js";
import { checkRoots, limitsOf, walk } from "./files.js";
import { LANGUAGES } from "./languages.js";
import type { FileModel } from "./model.js";
import { available, parseFile } from "./parse.js";

export interface CodeIndexOptions {
  languages?: readonly string[] | null;
  ignore?: readonly string[] | null;
  limits?: Partial<CodeLimits> | null;
}

const INDEX_KEYS = keysOf<CodeIndexOptions>({ languages: true, ignore: true, limits: true });

/**
 * Validate an optional list of strings.
 *
 * @param name (string): the argument name, for the error.
 * @param value (unknown): the value.
 * @return (string[] | null): a copy of the list, or null.
 */
function strings(name: string, value: unknown): string[] | null {
  if (value == null) return null;
  if (!Array.isArray(value)) throw new ValidationError(`${name} must be a list of strings, got ${typeName(value)}`);
  for (const item of value) {
    if (typeof item !== "string") {
      throw new ValidationError(`${name} must be a list of strings, got an item of type ${typeName(item)}`);
    }
  }
  return [...value];
}

export class Code {
  constructor(
    private readonly graph: GraphAccess,
    private readonly insert: Insert,
  ) {}

  /**
   * Index source code into the graph: files, declarations, module references, and call sites, with evidence.
   *
   * Each file is a source whose id is its path relative to its root (prefixed with the root's directory name when there are several roots), written as a replacement of that source, so what it no longer states is retired. The project is never run, built, or installed.
   *
   * @param roots (string | readonly string[]): one directory, or up to eight that form one graph.
   * @param options (CodeIndexOptions): the language ids to index (null for every language with an installed grammar), extra ignore patterns in .gitignore syntax applied at each root, and bounds on files, bytes, entries, entities, and relations.
   * @return (CodeIndexResult): each file's status, the skipped files with reasons, the notices, and the warnings.
   */
  async index(roots: string | readonly string[], options: CodeIndexOptions = {}): Promise<CodeIndexResult> {
    checkOptions("code.index", options, INDEX_KEYS);
    const paths = typeof roots === "string" ? [roots] : roots;
    if (!Array.isArray(paths)) {
      throw new ValidationError(`roots must be a path or a list of paths, got ${typeName(roots)}`);
    }
    const selected = strings("languages", options.languages);
    for (const language of selected ?? []) {
      if (!LANGUAGES.has(language)) {
        throw new ValidationError(
          `unknown language ${pyRepr(language)}${keyHint(language, [...LANGUAGES.keys()], "languages")}`,
        );
      }
    }
    const patterns = strings("ignore", options.ignore) ?? [];
    const bounds = limitsOf(options.limits);
    const [real, prefixes] = await checkRoots([...paths]);
    const found = await walk(real, prefixes, { languages: selected, patterns, limits: bounds, available });
    const skipped: CodeSkip[] = [...found.skipped];
    const notices: CodeNotice[] = [...found.notices];
    const models: FileModel[] = [];
    for (const source of found.files) {
      let model: FileModel;
      try {
        model = await parseFile(source);
      } catch {
        skipped.push({ path: source.source_id, reason: "unparsable", message: "the parser could not read it" });
        continue;
      }
      models.push(model);
      notices.push(...model.notices);
    }
    assignIds({ roots: real, names: prefixes, files: models });
    const facts = models.map((model) => [model, fileFacts(model, [])] as const);
    for (const kind of ["entities", "relations"] as const) {
      const bound = bounds[kind];
      if (facts.reduce((sum, [, f]) => sum + f[kind].length, 0) > bound) {
        throw new ValidationError(
          `code index exceeds ${bound} ${kind}; index a narrower folder or raise the ${kind} limit`,
        );
      }
    }
    const [files, warnings] = await this.write(facts);
    return {
      roots: real,
      files: files.sort((a, b) => comparePy(a.path, b.path)),
      skipped: skipped.sort((a, b) => comparePy(a.path, b.path)),
      notices: notices.sort((a, b) => comparePy(a.path, b.path) || (a.line ?? 0) - (b.line ?? 0)),
      ignored: found.ignored,
      warnings,
    };
  }

  /**
   * Write each file's facts as a replacement of its source.
   *
   * @param facts (readonly (readonly [FileModel, FileFacts])[]): each parsed file with the facts it states.
   * @return ([CodeFile[], InsertWarning[]]): each file's status, and the warnings of the writes.
   */
  private async write(facts: readonly (readonly [FileModel, FileFacts])[]): Promise<[CodeFile[], InsertWarning[]]> {
    const ids = facts.map(([model]) => model.id);
    const stored = await this.graph.read((store, ns) => ops.nodesById(store, ns, L_ENTITY, ids));
    const files: CodeFile[] = [];
    const warnings: InsertWarning[] = [];
    for (const [model, fact] of facts) {
      const source = model.source;
      const result = await this.insert.apply(
        parseOrThrow(Extraction, fact, "facts"),
        {
          source_id: source.source_id,
          parsed_text: source.text,
          media_type: "text/plain",
          metadata: { language: source.language },
          default_event_time: null,
          warnings: [],
          replace_source: true,
        },
        null,
        null,
        null,
        null,
      );
      files.push({
        path: source.source_id,
        status: stored.has(model.id) ? "updated" : "added",
        language: source.language,
        source_version: result.source_version,
        entities: fact.entities.length,
        relations: fact.relations.length,
        source_diff: result.source_diff,
      });
      warnings.push(...result.warnings);
    }
    return [files, warnings];
  }
}
