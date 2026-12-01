from __future__ import annotations

import re

__all__ = ["clean_type"]

_TYPE = re.compile(r"(?a)^[A-Za-z_$][A-Za-z0-9_$]*(?:(?:\.|::|\\)[A-Za-z_$][A-Za-z0-9_$]*)*$")
_WRAPPERS = re.compile(r"(?a)^(?:typing\.)?(?:Optional|Box|Rc|Arc|RefCell|Option|Promise)\s*[\[<](.*)[\]>]$", re.S)
_ELEMS = re.compile(
    r"(?a)^(?:typing\.)?(?:list|List|Sequence|Iterable|Iterator|set|Set|frozenset|Array|ReadonlyArray|Vec|"
    r"ArrayList|IEnumerable|IList|MutableList|Collection)\s*[\[<](.*)[\]>]$",
    re.S,
)
_NULLS = frozenset({"None", "null", "undefined", "nil"})


def _split_top(text: str, sep: str) -> list[str]:
    """Split on a one-character separator that is not nested in brackets.

    @param text (str): the text.
    @param sep (str): the separator.
    @return (list[str]): the stripped parts.
    """
    parts: list[str] = []
    depth = start = 0
    for i, ch in enumerate(text):
        if ch in "[<({":
            depth += 1
        elif ch in "]>)}":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    parts.append(text[start:].strip())
    return parts


def clean_type(text: str) -> str:
    """Reduce a written type to the class it names: "type:Name", or "elems:Name" for a collection of it.

    @param text (str): the type as written, with an optional leading ":" or "->".
    @return (str): the descriptor, or "" when the text names no single type.
    """
    t = text.strip()
    for _ in range(8):
        before = t
        t = t.removeprefix("->").removeprefix(":").strip().strip("&*?! ").removeprefix("mut ").strip()
        if len(t) >= 2 and t[0] in "\"'" and t[-1] == t[0]:
            t = t[1:-1]
        parts = [p for p in _split_top(t, "|") if p not in _NULLS]
        t = parts[0] if len(parts) == 1 else t
        found = _WRAPPERS.match(t)
        t = found.group(1).strip() if found else t
        if t == before:
            break
    kind = "type"
    found = _ELEMS.match(t)
    if found:
        kind, t = "elems", _split_top(found.group(1), ",")[0]
    elif t.endswith("[]") or t.startswith("[]"):
        kind, t = "elems", t.strip("[]")
    while True:
        stripped = re.sub(r"(?a)<[^<>]*>|\[[^\[\]]*\]", "", t)
        if stripped == t:
            break
        t = stripped
    t = t.strip("&* ")
    if not _TYPE.match(t) or t in ("var", "auto", "dynamic", "_"):
        return ""
    return kind + ":" + t
