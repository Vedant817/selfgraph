from __future__ import annotations

from typing import TYPE_CHECKING

from .chunking import Chunk, chunk_markdown, chunk_text
from .extractor import LLMExtractor
from .prompts import DEFAULT_PROMPTS, render

if TYPE_CHECKING:
    from .basic import NERExtractor

__all__ = ["LLMExtractor", "NERExtractor", "DEFAULT_PROMPTS", "render", "chunk_text", "chunk_markdown", "Chunk"]


def __getattr__(name: str):
    if name == "NERExtractor":
        from .basic import NERExtractor

        return NERExtractor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
