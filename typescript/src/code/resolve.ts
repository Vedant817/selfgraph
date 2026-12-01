import { pyStrip } from "../internal/py.js";

const WS = "[ \\t\\n\\r\\f\\v]";
const TYPE = /^[A-Za-z_$][A-Za-z0-9_$]*(?:(?:\.|::|\\)[A-Za-z_$][A-Za-z0-9_$]*)*$/;
const WRAPPERS = new RegExp(
  `^(?:typing\\.)?(?:Optional|Box|Rc|Arc|RefCell|Option|Promise)${WS}*[[<]([\\s\\S]*)[\\]>]$`,
);
const ELEMS = new RegExp(
  "^(?:typing\\.)?(?:list|List|Sequence|Iterable|Iterator|set|Set|frozenset|Array|ReadonlyArray|Vec|" +
    `ArrayList|IEnumerable|IList|MutableList|Collection)${WS}*[[<]([\\s\\S]*)[\\]>]$`,
);
const NULLS = new Set(["None", "null", "undefined", "nil"]);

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
