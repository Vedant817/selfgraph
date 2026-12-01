from __future__ import annotations

import re
from bisect import bisect_right
from typing import Any

from ._languages import tables
from ._model import Declaration, FileModel, ProjectModel, ResolvedEdge

__all__ = ["clean_type", "resolve"]

TYPE_KINDS = frozenset({"class", "struct", "interface", "enum", "type"})
_IDENT = re.compile(r"(?a)^[$@#]?[A-Za-z_][A-Za-z0-9_$]*$")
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


class _Sym:
    def __init__(self, decl: Declaration) -> None:
        self.decl, self.kind, self.name, self.id = decl, decl.kind, decl.name, decl.id
        self.parent: _Sym | None = None


class _Scope:
    def __init__(self, start: int, end: int) -> None:
        self.start, self.end = start, end
        self.parent: _Scope | None = None
        self.decl: _Sym | None = None
        self.names: dict[str, list[tuple[str, Any]]] = {}


class _File:
    def __init__(self, model: FileModel) -> None:
        source = model.source
        self.model, self.sid = model, source.source_id
        self.r: dict[str, Any] = tables(source.language).get("resolve", {})
        self.syms = [_Sym(decl) for decl in model.declarations]
        whole = len(source.text.rstrip())
        inner = [(a, b) for a, b in model.scopes if a > 0 or b < whole]
        spans = sorted({(0, len(source.text) + 1), *inner}, key=lambda s: (s[0], -s[1]))
        self.scopes = [_Scope(a, b) for a, b in spans]
        self.scope_starts = [s.start for s in self.scopes]
        stack: list[_Scope] = []
        for scope in self.scopes:
            while stack and stack[-1].end < scope.end:
                stack.pop()
            scope.parent = stack[-1] if stack else None
            stack.append(scope)
        self.top = self.scopes[0]


def _innermost(starts: list[int], items: list[Any], offset: int, up: Any) -> Any:
    """The innermost of nested spans that holds an offset.

    @param starts (list[int]): the span starts, sorted.
    @param items (list[Any]): the spans, in the same order.
    @param offset (int): the offset.
    @param up (Any): a function that returns a span's end and its enclosing span.
    @return (Any): the span, or None.
    """
    i = bisect_right(starts, offset) - 1
    current = items[i] if i >= 0 else None
    while current is not None:
        end, parent = up(current)
        if offset < end:
            return current
        current = parent
    return None


class _Resolver:
    def __init__(self, project: ProjectModel) -> None:
        self.files = [_File(m) for m in sorted(project.files, key=lambda m: m.source.source_id)]
        for f in self.files:
            self._index(f)

    def _index(self, f: _File) -> None:
        """Bind a file's declarations and variables in the scopes that hold them.

        @param f (_File): the file.
        @return (None): nothing.
        """
        spans = {(s.start, s.end): s for s in f.scopes}
        for sym in f.syms:
            decl = sym.decl
            sym.parent = f.syms[decl.parent] if decl.parent is not None else None
            own = spans.get((decl.span.start, decl.span.end))
            if own is not None:
                own.decl = sym
            if decl.owner_type or (sym.kind == "method" and (sym.parent is None or sym.parent.kind not in TYPE_KINDS)):
                continue
            scope = self._scope_at(f, decl.span.start)
            while scope.parent is not None and scope.start >= decl.span.start and scope.end <= decl.span.end:
                scope = scope.parent
            scope.names.setdefault(sym.name, []).append(("sym", sym))
        for b in f.model.bindings:
            if b.kind in ("var", "loop", "enter"):
                self._scope_at(f, b.span.start).names.setdefault(b.name, []).append(("var", b))

    def _scope_at(self, f: _File, offset: int) -> _Scope:
        """The innermost scope of a file that holds an offset.

        @param f (_File): the file.
        @param offset (int): the character offset.
        @return (_Scope): the scope.
        """
        return _innermost(f.scope_starts, f.scopes, offset, lambda s: (s.end, s.parent)) or f.top

    def _lookup(self, f: _File, offset: int, name: str) -> tuple[str, Any, str] | None:
        """Find what a plain name means at an offset, innermost scope first.

        @param f (_File): the file.
        @param offset (int): where the name is used.
        @param name (str): the name.
        @return (tuple[str, Any, str] | None): ("sym", declaration, "scope") or ("var", (file, bindings), "scope").
        """
        scope: _Scope | None = self._scope_at(f, offset)
        start = scope
        while scope is not None:
            private = scope is not start and scope.decl is not None and scope.decl.kind in TYPE_KINDS
            entries = [] if private and f.r.get("private_class_scope") else scope.names.get(name, [])
            for kind, value in entries:
                if kind == "sym":
                    return "sym", value, "scope"
            held = [value for kind, value in entries if kind == "var"]
            if held:
                return "var", (f, held), "scope"
            scope = scope.parent
        return None

    def _resolve(self, f: _File, offset: int, callee: str) -> tuple[_Sym, str] | None:
        """Resolve a callee to the declaration it calls, or refuse when its scopes do not determine it.

        @param f (_File): the file.
        @param offset (int): where the call is.
        @param callee (str): the callee as written.
        @return (tuple[_Sym, str] | None): the target and how it was found.
        """
        if not _IDENT.match(callee):
            return None
        found = self._lookup(f, offset, callee)
        return (found[1], found[2]) if found is not None and found[0] == "sym" else None

    def edges(self) -> list[ResolvedEdge]:
        """Resolve every call of the project.

        @return (list[ResolvedEdge]): the edges, file by file in path order, each in document order.
        """
        out: list[ResolvedEdge] = []
        for f in self.files:
            model = f.model
            for call in model.calls:
                found = self._resolve(f, call.span.start, call.callee)
                if found is None or found[0].kind == "namespace":
                    continue
                target, how = found
                rtype = "CONSTRUCTS" if target.kind in TYPE_KINDS else "CALLS"
                caller = model.declarations[call.caller].id if call.caller is not None else model.id
                out.append(ResolvedEdge(f.sid, caller, rtype, target.id, call.span, call.excerpt, how))
        return out


def resolve(project: ProjectModel) -> list[ResolvedEdge]:
    """Resolve the calls of a parsed project into edges between its entities.

    A call is linked only when lexical scopes determine its target; any other call stays a call site. Nothing is
    matched by a name's spelling alone.

    @param project (ProjectModel): the parsed project, with entity ids assigned.
    @return (list[ResolvedEdge]): the resolved edges, each attributed to the file whose text states it.
    """
    return _Resolver(project).edges()
