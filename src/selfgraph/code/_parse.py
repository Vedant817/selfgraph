from __future__ import annotations

import importlib
import re
from bisect import bisect_left
from functools import cache
from typing import Any

from ._languages import DATA, LANGUAGES, tables
from ._model import Declaration, FileModel, SourceFile, Span

__all__ = ["available", "parse_file"]

_LIMITS = DATA["excerpts"]
_METHOD_OWNERS = frozenset(DATA["method_owners"])
_NAME_TYPES = ("identifier", "simple_identifier", "type_identifier", "word", "object_reference")
_DECLARATOR_NAMES = ("identifier", "field_identifier", "operator_name")
_WS = re.compile(r"\s+")


@cache
def _grammar(language: str) -> Any:
    """Load a language's tree-sitter grammar and its declaration query, or None when the grammar is not installed.

    @param language (str): the language id.
    @return (Any): a (Language, Query) pair, or None.
    """
    spec = LANGUAGES[language]["grammar"]
    try:
        import tree_sitter

        module = importlib.import_module(spec["module"])
    except ImportError:
        return None
    lang = tree_sitter.Language(getattr(module, spec["function"])())
    types = tables(language).get("declarations", {})
    query = "[" + " ".join(f"({node})" for node in types) + "] @decl" if types else ""
    return lang, tree_sitter.Query(lang, query)


def available(language: str) -> bool:
    """Report whether a language's grammar is installed.

    @param language (str): the language id.
    @return (bool): True when the grammar loads.
    """
    return LANGUAGES[language]["grammar"] is not None and _grammar(language) is not None


class _Text:
    def __init__(self, text: str, data: bytes) -> None:
        self.text = text
        self.data = data
        self.cont = None if len(text) == len(data) else [m.start() for m in re.finditer(rb"[\x80-\xbf]", data)]
        self.line_starts = [0, *(m.end() for m in re.finditer("\n", text))]

    def offset(self, byte: int) -> int:
        """Turn a UTF-8 byte offset into a character offset.

        @param byte (int): the byte offset.
        @return (int): the character offset.
        """
        return byte if self.cont is None else byte - bisect_left(self.cont, byte)

    def node(self, node: Any) -> str:
        """The text a syntax node covers.

        @param node (Any): the node.
        @return (str): its text.
        """
        return self.data[node.start_byte : node.end_byte].decode("utf-8")

    def span(self, node: Any) -> Span:
        """Where a syntax node sits, in characters and 1-based lines and columns.

        @param node (Any): the node.
        @return (Span): its span.
        """
        start, end = self.offset(node.start_byte), self.offset(node.end_byte)
        row, end_row = node.start_point[0], node.end_point[0]
        return Span(
            start=start,
            end=end,
            line=row + 1,
            column=start - self.line_starts[row] + 1,
            end_line=end_row + 1,
            end_column=end - self.line_starts[end_row] + 1,
        )


def _clean(text: str, limit: int) -> str:
    """Collapse whitespace runs to one space, trim, and cut to a length.

    @param text (str): the text.
    @param limit (int): the most characters to keep.
    @return (str): the cleaned text.
    """
    return _WS.sub(" ", text).strip()[:limit]


def _first_of(node: Any, types: tuple[str, ...] | list[str]) -> Any:
    """The first named child of one of the given types.

    @param node (Any): the parent node.
    @param types (tuple[str, ...] | list[str]): the node types.
    @return (Any): the child, or None.
    """
    for child in node.named_children:
        if child.type in types:
            return child
    return None


def _identifier(node: Any) -> Any:
    """Find the node that names a declaration: its name field, its declarator chain, or a leading identifier.

    @param node (Any): the declaration node.
    @return (Any): the name node, or None.
    """
    name = node.child_by_field_name("name")
    if name is not None:
        return name
    declarator = node.child_by_field_name("declarator")
    while declarator is not None:
        if declarator.type in _DECLARATOR_NAMES:
            return declarator
        if declarator.type == "qualified_identifier":
            qualified = declarator.child_by_field_name("name")
            while qualified is not None and qualified.type == "qualified_identifier":
                inner = qualified.child_by_field_name("name")
                if inner is None:
                    break
                qualified = inner
            if qualified is not None:
                return qualified
        declarator = declarator.child_by_field_name("declarator")
    return _first_of(node, _NAME_TYPES)


def _declaration(t: dict[str, Any], node: Any) -> tuple[str, Any] | None:
    """Decide whether a node declares something, returning its kind and the node that names it.

    @param t (dict[str, Any]): the language tables.
    @param node (Any): a captured node.
    @return (tuple[str, Any] | None): the kind and the name node, or None when the node declares nothing.
    """
    spec = t["declarations"].get(node.type)
    if spec is None:
        return None
    if isinstance(spec, str):
        return spec, _identifier(node)
    if "requires" in spec and node.child_by_field_name(spec["requires"]) is None:
        return None
    kind = spec.get("kind")
    if "field" in spec:
        child = node.child_by_field_name(spec["field"])
        kind = spec["kinds"].get(child.type if child is not None else "", kind)
    for child in node.children:
        if not child.is_named and child.type in spec.get("tokens", {}):
            kind = spec["tokens"][child.type]
            break
    if kind is None:
        return None
    if "name" in spec:
        name = node.child_by_field_name(spec["name"])
    elif "name_types" in spec:
        name = _first_of(node, spec["name_types"])
    else:
        name = _identifier(node)
    return kind, name


def parse_file(source: SourceFile) -> FileModel:
    """Parse one source file into its declarations, each with its qualified name, parent, span, and excerpts.

    @param source (SourceFile): the file, with its language and text.
    @return (FileModel): the parsed file; raises RuntimeError when the parser returns no tree.
    """
    import tree_sitter

    lang, query = _grammar(source.language)
    t = tables(source.language)
    data = source.text.encode("utf-8")
    text = _Text(source.text, data)
    tree = tree_sitter.Parser(lang).parse(data)
    if tree is None:
        raise RuntimeError("the parser returned no tree")
    model = FileModel(source=source, lines=len(text.line_starts))
    nodes = tree_sitter.QueryCursor(query).captures(tree.root_node).get("decl", [])
    stack: list[tuple[int, int]] = []
    for node in sorted(nodes, key=lambda n: (n.start_byte, -n.end_byte, n.type)):
        while stack and stack[-1][1] <= node.start_byte:
            stack.pop()
        parent = stack[-1][0] if stack else None
        declared = _declaration(t, node)
        if declared is None or declared[1] is None:
            continue
        kind, name_node = declared
        name = _clean(text.node(name_node), _LIMITS["callee"])
        if not name:
            continue
        owner = model.declarations[parent] if parent is not None else None
        if kind == "function" and owner is not None and owner.kind in _METHOD_OWNERS:
            kind = "method"
        body = text.node(node)
        model.declarations.append(
            Declaration(
                kind=kind,
                name=name,
                qualified=owner.qualified + "." + name if owner is not None else name,
                parent=parent,
                span=text.span(node),
                signature=body.split("\n", 1)[0].rstrip()[: _LIMITS["signature"]],
                excerpt=body[: _LIMITS["declaration"]],
            )
        )
        stack.append((len(model.declarations) - 1, node.end_byte))
    return model
