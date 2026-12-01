from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["Span", "Declaration", "SourceFile", "FileModel"]


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    line: int
    column: int
    end_line: int
    end_column: int


@dataclass
class Declaration:
    kind: str
    name: str
    qualified: str
    parent: int | None
    span: Span
    signature: str
    excerpt: str


@dataclass
class SourceFile:
    root: int
    path: str
    source_id: str
    language: str
    text: str


@dataclass
class FileModel:
    source: SourceFile
    lines: int
    declarations: list[Declaration] = field(default_factory=list)
