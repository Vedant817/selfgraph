from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import Any

__all__ = ["DATA", "LANGUAGES", "language_for", "tables"]

DATA: dict[str, Any] = json.loads(resources.files(__package__).joinpath("languages.json").read_text("utf-8"))
LANGUAGES: dict[str, dict[str, Any]] = {lang["id"]: lang for lang in DATA["languages"]}
_BY_EXTENSION = {ext: lang for lang in DATA["languages"] for ext in lang["extensions"]}


def language_for(name: str) -> dict[str, Any] | None:
    """The language a file name belongs to, by its last extension, ignoring case.

    @param name (str): the file name.
    @return (dict[str, Any] | None): the language entry, or None when no language claims the extension.
    """
    dot = name.rfind(".")
    return _BY_EXTENSION.get(name[dot:].lower()) if dot > 0 else None


@cache
def tables(language: str) -> dict[str, Any]:
    """The declaration, call, and import tables of a language, following a shared "tables" entry.

    @param language (str): the language id.
    @return (dict[str, Any]): the language entry that holds its tables.
    """
    entry = LANGUAGES[language]
    return LANGUAGES[entry["tables"]] if "tables" in entry else entry
