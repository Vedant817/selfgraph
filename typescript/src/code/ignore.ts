export interface Rule {
  base: string;
  pattern: RegExp;
  negate: boolean;
  dirOnly: boolean;
}

const SPECIAL = new Set("\\^$.|?*+()[]{}/");
const CLASS_SPECIAL = new Set("\\^[]-");

/**
 * Escape a character that means something in a regex.
 *
 * @param ch (string): the character.
 * @param special (Set<string>): the characters to escape.
 * @return (string): the character, escaped when special.
 */
function escaped(ch: string, special: Set<string> = SPECIAL): string {
  return special.has(ch) ? `\\${ch}` : ch;
}

/**
 * Translate a bracket expression starting after its "[" into a regex class.
 *
 * @param body (string[]): the pattern's code points.
 * @param start (number): the index just past "[".
 * @return ([string, number] | null): the class and the index past "]", or null when the bracket never closes.
 */
function bracket(body: string[], start: number): [string, number] | null {
  let out = "[";
  let i = start;
  if (i < body.length && (body[i] === "!" || body[i] === "^")) {
    out += "^";
    i++;
  }
  let first = true;
  while (i < body.length) {
    const ch = body[i]!;
    if (ch === "]" && !first) return [`(?!/)${out}]`, i + 1];
    if (ch === "\\" && i + 1 < body.length) {
      out += escaped(body[i + 1]!, CLASS_SPECIAL);
      i += 2;
    } else if (ch === "-" && !first && i + 1 < body.length && body[i + 1] !== "]") {
      out += "-";
      i++;
    } else {
      out += escaped(ch, CLASS_SPECIAL);
      i++;
    }
    first = false;
  }
  return null;
}

/**
 * Translate the body of an ignore pattern into a regex over a slash-separated path.
 *
 * @param pattern (string): the pattern without its negation, leading slash, or trailing slash.
 * @return (string): the regex source, without anchors.
 */
function translate(pattern: string): string {
  const body = Array.from(pattern);
  const at = (i: number, text: string) => body.slice(i, i + text.length).join("") === text;
  let out = "";
  let i = 0;
  while (i < body.length) {
    if (at(i, "**/") && (i === 0 || body[i - 1] === "/")) {
      out += "(?:.*/)?";
      i += 3;
    } else if (at(i, "**") && i + 2 === body.length && (i === 0 || body[i - 1] === "/")) {
      out += ".*";
      i += 2;
    } else if (body[i] === "*") {
      while (i < body.length && body[i] === "*") i++;
      out += "[^/]*";
    } else if (body[i] === "?") {
      out += "[^/]";
      i++;
    } else if (body[i] === "[") {
      const found = bracket(body, i + 1);
      if (found === null) {
        out += "\\[";
        i++;
      } else {
        out += found[0];
        i = found[1];
      }
    } else if (body[i] === "\\" && i + 1 < body.length) {
      out += escaped(body[i + 1]!);
      i += 2;
    } else {
      out += escaped(body[i]!);
      i++;
    }
  }
  return out;
}

/**
 * Parse ignore-file text with gitignore syntax into rules, skipping patterns that never compile.
 *
 * @param text (string): the file content, one pattern per line.
 * @param base (string): the directory the file sits in, relative to the root, "" for the root.
 * @return (Rule[]): the rules in file order.
 */
export function parseRules(text: string, base: string): Rule[] {
  const rules: Rule[] = [];
  for (const raw of text.split("\n")) {
    let line = raw.replace(/\r+$/, "");
    while (line.endsWith(" ") && !line.endsWith("\\ ")) line = line.slice(0, -1);
    if (!line || line.startsWith("#")) continue;
    const negate = line.startsWith("!");
    if (negate || line.startsWith("\\!") || line.startsWith("\\#")) line = line.slice(1);
    const dirOnly = line.endsWith("/");
    line = line.replace(/\/+$/, "");
    if (!line) continue;
    const anchored = line.includes("/");
    line = line.replace(/^\/+/, "");
    if (!line) continue;
    let pattern: RegExp;
    try {
      pattern = new RegExp(`${anchored ? "^" : "^(?:.*/)?"}${translate(line)}$`, "su");
    } catch {
      continue;
    }
    rules.push({ base, pattern, negate, dirOnly });
  }
  return rules;
}

/**
 * Decide whether a path is ignored: the last rule that matches it wins, and a negated rule keeps it.
 *
 * @param rules (Rule[]): the rules in effect, outermost file first.
 * @param path (string): the path relative to the root, with forward slashes.
 * @param isDir (boolean): whether the path is a directory.
 * @return (boolean): true when the path is ignored.
 */
export function ignored(rules: readonly Rule[], path: string, isDir: boolean): boolean {
  let verdict = false;
  for (const rule of rules) {
    if (rule.dirOnly && !isDir) continue;
    let local = path;
    if (rule.base) {
      if (!path.startsWith(`${rule.base}/`)) continue;
      local = path.slice(rule.base.length + 1);
    }
    if (rule.pattern.test(local)) verdict = !rule.negate;
  }
  return verdict;
}
