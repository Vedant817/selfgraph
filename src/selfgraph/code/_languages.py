from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..models import Entity

__all__ = ["DATA", "LANGUAGES", "constructs", "language_for", "tables"]

DATA: dict[str, Any] = json.loads(resources.files(__package__).joinpath("languages.json").read_text("utf-8"))
LANGUAGES: dict[str, dict[str, Any]] = {lang["id"]: lang for lang in DATA["languages"]}
_BY_EXTENSION = {ext: lang for lang in DATA["languages"] for ext in lang["extensions"]}
_OWNERS = frozenset(DATA["types"][kind] for kind in DATA["method_owners"])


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


def constructs(owner: Entity, member: Entity) -> bool:
    """Tell whether a method is a constructor of the type that holds it, by its language's initializer names.

    @param owner (Entity): the type that contains the method.
    @param member (Entity): the method.
    @return (bool): True when constructing the type runs the method.
    """
    language = member.properties.get("language")
    if (
        owner.type not in _OWNERS
        or member.type != DATA["types"]["method"]
        or not isinstance(language, str)
        or language not in LANGUAGES
    ):
        return False
    rules = tables(language).get("resolve", {})
    name = member.name.rsplit(".", 1)[-1]
    return name in rules.get("initializers", ()) or (
        rules.get("named_initializers", False) and name == owner.name.rsplit(".", 1)[-1]
    )
