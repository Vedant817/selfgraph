from __future__ import annotations

import posixpath
import re
from bisect import bisect_right
from typing import Any

from ._languages import tables
from ._model import Binding, Declaration, FileModel, ProjectModel, ResolvedEdge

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


def _norm(path: str) -> str:
    """Collapse "." and ".." segments of a slash-separated path.

    @param path (str): the path.
    @return (str): the normalized path, "" for the root itself.
    """
    parts: list[str] = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        else:
            parts.append(part)
    return "/".join(parts)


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
        self.stars: list[Binding] = []


class _File:
    def __init__(self, model: FileModel) -> None:
        source = model.source
        self.model, self.sid, self.root, self.path = model, source.source_id, source.root, source.path
        self.dir = posixpath.dirname(source.path)
        self.r: dict[str, Any] = tables(source.language).get("resolve", {})
        self.m: dict[str, Any] = self.r.get("modules") or {}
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
        self.roots = project.roots
        self.files = [_File(m) for m in sorted(project.files, key=lambda m: m.source.source_id)]
        self.by_path = {(f.root, f.path): f for f in self.files}
        self.cache: dict[Any, Any] = {}
        self.active: set[Any] = set()
        for f in self.files:
            self._index(f)

    def _index(self, f: _File) -> None:
        """Bind a file's declarations, variables, and imports in the scopes that hold them.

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
            scope = self._scope_at(f, b.span.start)
            if b.kind in ("var", "loop", "enter"):
                scope.names.setdefault(b.name, []).append(("var", b))
            elif b.kind == "import":
                scope.names.setdefault(self._local(f, b), []).append(("import", b))
            elif b.kind == "star":
                scope.stars.append(b)

    def _scope_at(self, f: _File, offset: int) -> _Scope:
        """The innermost scope of a file that holds an offset.

        @param f (_File): the file.
        @param offset (int): the character offset.
        @return (_Scope): the scope.
        """
        return _innermost(f.scope_starts, f.scopes, offset, lambda s: (s.end, s.parent)) or f.top

    def _local(self, f: _File, b: Binding) -> str:
        """The name an import binds when the query names none: its member, or the first or last module segment.

        @param f (_File): the file.
        @param b (Binding): the import binding.
        @return (str): the local name.
        """
        if b.name:
            return b.name
        module, _, member = b.value.partition("#")
        if member:
            return member
        parts = [p for p in module.split(f.m.get("separator", "/")) if p not in ("", ".", "..")]
        if not parts:
            return ""
        return parts[0] if f.m.get("local") == "first" else parts[-1]

    def _lookup(self, f: _File, offset: int, name: str) -> tuple[str, Any, str] | None:
        """Find what a plain name means at an offset, innermost scope first, through the imports that bind it.

        @param f (_File): the file.
        @param offset (int): where the name is used.
        @param name (str): the name.
        @return (tuple[str, Any, str] | None): ("sym", declaration, how), ("var", (file, bindings), how), or
            ("mod", module, how), where how is "scope" or "import".
        """
        scope: _Scope | None = self._scope_at(f, offset)
        start = scope
        while scope is not None:
            private = scope is not start and scope.decl is not None and scope.decl.kind in TYPE_KINDS
            entries = [] if private and f.r.get("private_class_scope") else scope.names.get(name, [])
            for kind, value in entries:
                if kind == "sym":
                    return "sym", value, "scope"
            for kind, value in entries:
                if kind == "import":
                    found = self._import(f, value)
                    if found is not None:
                        return found[0], found[1], "import"
            held = [value for kind, value in entries if kind == "var"]
            if held:
                return "var", (f, held), "scope"
            for star in scope.stars:
                found = self._member(self._import(f, star), name)
                if found is not None and found[0] != "mod":
                    return found[0], found[1], "import"
            scope = scope.parent
        return None

    def _import(self, f: _File, b: Binding) -> tuple[str, Any] | None:
        """Resolve an import binding to the declaration, variable, or module it names.

        @param f (_File): the importing file.
        @param b (Binding): the binding.
        @return (tuple[str, Any] | None): ("sym", declaration), ("var", ...), or ("mod", module), or None.
        """
        key = ("import", f.sid, b.span.start, b.value)
        if key in self.cache:
            return self.cache[key]
        if key in self.active:
            return None
        self.active.add(key)
        module, _, member = b.value.partition("#")
        sep = f.m.get("separator", "/")
        if not member and not b.name and f.m.get("local") == "first":
            module = module.split(sep)[0]
        result = self._module(f, module)
        if member:
            result = self._member(result, member) or self._module(f, self._join(f, module, member))
        elif result is None and sep in module.strip(sep):
            parent, _, last = module.rpartition(sep)
            result = self._member(self._module(f, parent), last)
        self.active.discard(key)
        self.cache[key] = result
        return result

    def _join(self, f: _File, module: str, name: str) -> str:
        """The name of a submodule.

        @param f (_File): the file the module name is written in.
        @param module (str): the module name.
        @param name (str): the submodule's name.
        @return (str): the joined name.
        """
        return module + name if module.endswith(".") else module + f.m.get("separator", "/") + name

    def _module(self, f: _File, text: str) -> tuple[str, Any] | None:
        """A module, as the files a module name or path stands for from a file.

        @param f (_File): the file the name is written in.
        @param text (str): the module name or path.
        @return (tuple[str, Any] | None): ("mod", (file, text, files)), or None when it is outside the roots.
        """
        files = self._files(f, text, False)
        return ("mod", (f, text, files)) if files else None

    def _member(self, target: tuple[str, Any] | None, name: str) -> tuple[str, Any] | None:
        """Find a name inside a module: what its top level binds, or a submodule.

        @param target (tuple[str, Any] | None): the module, or None.
        @param name (str): the name.
        @return (tuple[str, Any] | None): ("sym", ...), ("var", ...), or ("mod", ...), or None when absent or
            ambiguous.
        """
        if target is None or target[0] != "mod":
            return None
        origin, text, files = target[1]
        found: list[tuple[str, Any]] = []
        for m in files:
            if name == "default":
                exported = [b.name for b in m.model.bindings if b.kind == "default"]
                hit = self._top(m, exported[0]) if exported else None
            else:
                hit = self._top(m, name)
            if hit is not None and hit not in found:
                found.append(hit)
        if not found:
            return self._module(origin, self._join(origin, text, name))
        return found[0] if len(found) == 1 else None

    def _top(self, m: _File, name: str) -> tuple[str, Any] | None:
        """What a file's top level binds under a name, including what it imports or re-exports.

        @param m (_File): the file.
        @param name (str): the name.
        @return (tuple[str, Any] | None): the binding, or None.
        """
        entries = m.top.names.get(name, [])
        for kind, value in entries:
            if kind == "sym":
                return "sym", value
        for kind, value in entries:
            if kind == "import":
                return self._import(m, value)
        held = [value for kind, value in entries if kind == "var"]
        if held:
            return "var", (m, held)
        for star in m.top.stars:
            hit = self._member(self._import(m, star), name)
            if hit is not None and hit[0] != "mod":
                return hit
        return None

    def _files(self, f: _File, text: str, relative: bool) -> list[_File]:
        """The indexed files a module name or path stands for, through the language's module table.

        @param f (_File): the file it is written in.
        @param text (str): the module name or path.
        @param relative (bool): whether the parser marked it relative to the file.
        @return (list[_File]): the files, empty when it names nothing inside the roots.
        """
        key = ("files", f.sid, text, relative)
        if key in self.cache:
            return self.cache[key]
        m = f.m
        sep = m.get("separator", "/")
        search = m.get("search", [])
        bases: list[tuple[int, str]] = []
        path = text
        if m.get("relative") == "dots" and text.startswith("."):
            dots = len(text) - len(text.lstrip("."))
            parts = f.dir.split("/") if f.dir else []
            bases = [(f.root, "/".join(parts[: max(0, len(parts) - dots + 1)]))]
            path = text[dots:].replace(sep, "/")
        elif relative or text.startswith(("./", "../")):
            bases = [(f.root, f.dir)]
        elif m:
            segs = [s for s in text.split(sep) if s] if sep != "/" else [text]
            anchor = m.get("anchors", {}).get(segs[0]) if segs else None
            if anchor is not None:
                bases, segs = [(f.root, self._anchor(f, anchor))], segs[1:]
            path = "/".join(segs)
            for where in search if anchor is None else []:
                if where == "ancestors":
                    parts = f.dir.split("/") if f.dir else []
                    bases.extend((f.root, "/".join(parts[:i])) for i in range(len(parts), -1, -1))
                else:
                    place = {"file": f.dir, "root": "", "lib": "lib"}.get(where)
                    bases.append((f.root, place if place is not None else self._anchor(f, where)))
            if "root" in search:
                bases.extend((i, "") for i in range(len(self.roots)) if i != f.root)
        out: list[_File] = []
        for root, base in bases:
            full = _norm(f"{base}/{path}")
            if full.startswith(".."):
                continue
            if m.get("directory"):
                out = [o for o in self.files if o.root == root and o.dir == full and o.r is f.r]
            else:
                names = [full + s for s in m.get("suffixes", [""])]
                compiled = m.get("compiled")
                if compiled and re.search(compiled, full):
                    stem = re.sub(compiled, "", full)
                    names = [stem + s for s in m["suffixes"] if s and "/" not in s] + names
                out = [self.by_path[(root, n)] for n in names if (root, n) in self.by_path][:1]
            if out:
                break
        self.cache[key] = out
        return out

    def _anchor(self, f: _File, anchor: str) -> str:
        """The directory a leading path segment such as crate, self, or super stands for.

        @param f (_File): the file.
        @param anchor (str): "crate", "module", or "parent".
        @return (str): the directory relative to the root.
        """
        module = f.dir if posixpath.basename(f.path) in f.m.get("index", []) else posixpath.splitext(f.path)[0]
        if anchor == "module":
            return module
        if anchor == "parent":
            return posixpath.dirname(module)
        parts = f.dir.split("/") if f.dir else []
        for i in range(len(parts), -1, -1):
            base = "/".join(parts[:i])
            if any((f.root, posixpath.join(base, marker)) in self.by_path for marker in f.m.get("markers", [])):
                return base
        return ""

    def _resolve(self, f: _File, offset: int, callee: str) -> tuple[_Sym, str] | None:
        """Resolve a callee to the declaration it calls, or refuse when its scopes and imports do not determine it.

        @param f (_File): the file.
        @param offset (int): where the call is.
        @param callee (str): the callee as written.
        @return (tuple[_Sym, str] | None): the target and how it was found ("scope" or "import").
        """
        if not _IDENT.match(callee):
            return None
        found = self._lookup(f, offset, callee)
        return (found[1], found[2]) if found is not None and found[0] == "sym" else None

    def edges(self) -> list[ResolvedEdge]:
        """Resolve every import and call of the project.

        @return (list[ResolvedEdge]): the edges, file by file in path order, each in document order.
        """
        out: list[ResolvedEdge] = []
        for f in self.files:
            model = f.model
            reexports = {b.span.start for b in model.bindings if b.kind == "reexport"}
            for ref in model.modules:
                targets = list(self._files(f, ref.specifier, ref.relative))
                for b in model.bindings:
                    if b.kind == "import" and ref.span.start <= b.span.start < ref.span.end:
                        found = self._import(f, b)
                        for target in found[1][2] if found is not None and found[0] == "mod" else []:
                            if target not in targets:
                                targets.append(target)
                rtype = "REEXPORTS" if ref.span.start in reexports else "IMPORTS"
                for target in targets:
                    if target is not f:
                        out.append(ResolvedEdge(f.sid, model.id, rtype, target.model.id, ref.span, ref.excerpt, "path"))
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
    """Resolve the imports and calls of a parsed project into edges between its entities.

    A module reference is linked to the indexed files it names, and a call only when lexical scopes and imports
    determine its target; any other call stays a call site. Nothing is matched by a name's spelling alone.

    @param project (ProjectModel): the parsed project, with entity ids assigned.
    @return (list[ResolvedEdge]): the resolved edges, each attributed to the file whose text states it.
    """
    return _Resolver(project).edges()
