from __future__ import annotations

from dataclasses import dataclass

__all__ = ["SourceFile"]


@dataclass
class SourceFile:
    root: int
    path: str
    source_id: str
    language: str
    text: str
