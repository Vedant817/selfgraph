from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from .. import _ops
from .._serde import L_ENTITY
from ..errors import ValidationError
from ..ids import type_name
from ..models import (
    CodeFile,
    CodeIndexResult,
    CodeLimits,
    CodeSkip,
    Extraction,
    InsertWarning,
    as_input,
    key_hint,
)
from ._facts import assign_ids, file_facts
from ._files import check_limits, check_roots, walk
from ._languages import LANGUAGES
from ._model import FileModel, ProjectModel, SourceFile
from ._parse import available, parse_file

if TYPE_CHECKING:
    from ..client import SelfGraph

__all__ = ["Code", "PARSE_WORKERS"]

PARSE_WORKERS = max(1, min(4, os.cpu_count() or 1))


def _strings(name: str, value: Any) -> list[str] | None:
    """Validate an optional list of strings.

    @param name (str): the argument name, for the error.
    @param value (Any): the value.
    @return (list[str] | None): a copy of the list, or None.
    """
    if value is None:
        return None
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValidationError(f"{name} must be a list of strings, got {type_name(value)}")
    for item in value:
        if not isinstance(item, str):
            raise ValidationError(f"{name} must be a list of strings, got an item of type {type_name(item)}")
    return list(value)


def _parse_all(files: list[SourceFile]) -> list[FileModel | None]:
    """Parse files in a bounded thread pool, keeping their order; a file the parser cannot read becomes None.

    @param files (list[SourceFile]): the files to parse.
    @return (list[FileModel | None]): each file's model, or None.
    """

    def run(source: SourceFile) -> FileModel | None:
        try:
            return parse_file(source)
        except (RuntimeError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=PARSE_WORKERS) as pool:
        return list(pool.map(run, files))


class Code:
    def __init__(self, client: SelfGraph) -> None:
        self._c = client

    async def index(
        self,
        roots: str | os.PathLike[str] | Sequence[str | os.PathLike[str]],
        *,
        languages: Sequence[str] | None = None,
        ignore: Sequence[str] | None = None,
        limits: CodeLimits | Mapping[str, Any] | None = None,
    ) -> CodeIndexResult:
        """Index source code into the graph: files, declarations, module references, and call sites, with evidence.

        Each file is a source whose id is its path relative to its root (prefixed with the root's directory name when
        there are several roots), written as a replacement of that source, so what it no longer states is retired.
        The project is never run, built, or installed.

        @param roots (str | os.PathLike[str] | Sequence[str | os.PathLike[str]]): one directory, or up to eight that
            form one graph.
        @param languages (Sequence[str] | None): the language ids to index, such as ["python", "typescript"], or None
            for every language with an installed grammar.
        @param ignore (Sequence[str] | None): extra ignore patterns in .gitignore syntax, applied at each root.
        @param limits (CodeLimits | Mapping[str, Any] | None): bounds on files, bytes, entries, entities, and relations.
        @return (CodeIndexResult): each file's status, the skipped files with reasons, the notices, and the warnings.
        """
        if isinstance(roots, str | os.PathLike):
            roots = [roots]
        if not isinstance(roots, Sequence):
            raise ValidationError(f"roots must be a path or a list of paths, got {type_name(roots)}")
        selected = _strings("languages", languages)
        for language in selected or []:
            if language not in LANGUAGES:
                raise ValidationError(
                    f"unknown language {language!r}{key_hint(language, list(LANGUAGES), 'languages')}"
                )
        patterns = _strings("ignore", ignore) or []
        bounds = check_limits(limits)
        real, prefixes = check_roots([os.fspath(r) if isinstance(r, os.PathLike) else r for r in roots])
        found = await asyncio.to_thread(
            walk, real, prefixes, languages=selected, patterns=patterns, limits=bounds, available=available
        )
        parsed = await asyncio.to_thread(_parse_all, found.files)
        skipped = list(found.skipped)
        notices = list(found.notices)
        models: list[FileModel] = []
        for source, model in zip(found.files, parsed, strict=True):
            if model is None:
                skipped.append(
                    CodeSkip(path=source.source_id, reason="unparsable", message="the parser could not read it")
                )
            else:
                models.append(model)
                notices.extend(model.notices)
        assign_ids(ProjectModel(roots=real, names=prefixes, files=models))
        facts = [(model, file_facts(model, [])) for model in models]
        for kind, bound in (("entities", bounds.entities), ("relations", bounds.relations)):
            if sum(len(f[kind]) for _, f in facts) > bound:
                raise ValidationError(
                    f"code index exceeds {bound} {kind}; index a narrower folder or raise the {kind} limit"
                )
        files, warnings = await self._write(facts)
        return CodeIndexResult(
            roots=real,
            files=sorted(files, key=lambda f: f.path),
            skipped=sorted(skipped, key=lambda s: s.path),
            notices=sorted(notices, key=lambda n: (n.path, n.line or 0)),
            ignored=found.ignored,
            warnings=warnings,
        )

    async def _write(self, facts: list[tuple[FileModel, dict[str, Any]]]) -> tuple[list[CodeFile], list[InsertWarning]]:
        """Write each file's facts as a replacement of its source.

        @param facts (list[tuple[FileModel, dict[str, Any]]]): each parsed file with the facts it states.
        @return (tuple[list[CodeFile], list[InsertWarning]]): each file's status, and the warnings of the writes.
        """
        reader = await self._c._reader()
        stored = await _ops._nodes_by_id(reader, self._c.namespace, L_ENTITY, [model.id for model, _ in facts])
        files: list[CodeFile] = []
        warnings: list[InsertWarning] = []
        for model, fact in facts:
            source = model.source
            result = await self._c._apply_facts(
                as_input(Extraction, fact, "facts"),
                source_id=source.source_id,
                parsed_text=source.text,
                media_type="text/plain",
                metadata={"language": source.language},
                default_event_time=None,
                replace_source=True,
            )
            files.append(
                CodeFile(
                    path=source.source_id,
                    status="updated" if model.id in stored else "added",
                    language=source.language,
                    source_version=result.source_version,
                    entities=len(fact["entities"]),
                    relations=len(fact["relations"]),
                    source_diff=result.source_diff,
                )
            )
            warnings.extend(result.warnings)
        return files, warnings
