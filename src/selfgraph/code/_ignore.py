from __future__ import annotations

import re
import warnings
from dataclasses import dataclass

__all__ = ["Rule", "parse_rules", "ignored"]

_SPECIAL = frozenset("\\^$.|?*+()[]{}/")
_CLASS_SPECIAL = frozenset("\\^[]-")


@dataclass(frozen=True)
class Rule:
    base: str
    pattern: re.Pattern[str]
    negate: bool
    dir_only: bool


def _escape(ch: str, special: frozenset[str] = _SPECIAL) -> str:
    """Escape a character that means something in a regex.

    @param ch (str): the character.
    @param special (frozenset[str]): the characters to escape.
    @return (str): the character, escaped when special.
    """
    return "\\" + ch if ch in special else ch


def _class(body: str, i: int) -> tuple[str, int] | None:
    """Translate a bracket expression starting after its "[" into a regex class.

    @param body (str): the pattern.
    @param i (int): the index just past "[".
    @return (tuple[str, int] | None): the class and the index past "]", or None when the bracket never closes.
    """
    out = "["
    if i < len(body) and body[i] in "!^":
        out += "^"
        i += 1
    first = True
    while i < len(body):
        ch = body[i]
        if ch == "]" and not first:
            return "(?!/)" + out + "]", i + 1
        if ch == "\\" and i + 1 < len(body):
            out += _escape(body[i + 1], _CLASS_SPECIAL)
            i += 2
        elif ch == "-" and not first and i + 1 < len(body) and body[i + 1] != "]":
            out += "-"
            i += 1
        else:
            out += _escape(ch, _CLASS_SPECIAL)
            i += 1
        first = False
    return None


def _translate(body: str) -> str:
    """Translate the body of an ignore pattern into a regex over a slash-separated path.

    @param body (str): the pattern without its negation, leading slash, or trailing slash.
    @return (str): the regex source, without anchors.
    """
    out = ""
    i = 0
    while i < len(body):
        if body.startswith("**/", i) and (i == 0 or body[i - 1] == "/"):
            out += "(?:.*/)?"
            i += 3
        elif body.startswith("**", i) and i + 2 == len(body) and (i == 0 or body[i - 1] == "/"):
            out += ".*"
            i += 2
        elif body[i] == "*":
            while i < len(body) and body[i] == "*":
                i += 1
            out += "[^/]*"
        elif body[i] == "?":
            out += "[^/]"
            i += 1
        elif body[i] == "[":
            found = _class(body, i + 1)
            if found is None:
                out += "\\["
                i += 1
            else:
                out += found[0]
                i = found[1]
        elif body[i] == "\\" and i + 1 < len(body):
            out += _escape(body[i + 1])
            i += 2
        else:
            out += _escape(body[i])
            i += 1
    return out


def parse_rules(text: str, base: str) -> list[Rule]:
    """Parse ignore-file text with gitignore syntax into rules, skipping patterns that never compile.

    @param text (str): the file content, one pattern per line.
    @param base (str): the directory the file sits in, relative to the root, "" for the root.
    @return (list[Rule]): the rules in file order.
    """
    rules: list[Rule] = []
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        while line.endswith(" ") and not line.endswith("\\ "):
            line = line[:-1]
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        if negate or line.startswith(("\\!", "\\#")):
            line = line[1:]
        dir_only = line.endswith("/")
        line = line.rstrip("/")
        if not line:
            continue
        anchored = "/" in line
        line = line.lstrip("/")
        if not line:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            try:
                pattern = re.compile(("^" if anchored else "^(?:.*/)?") + _translate(line) + "$", re.DOTALL)
            except re.error:
                continue
        rules.append(Rule(base=base, pattern=pattern, negate=negate, dir_only=dir_only))
    return rules


def ignored(rules: list[Rule], path: str, is_dir: bool) -> bool:
    """Decide whether a path is ignored: the last rule that matches it wins, and a negated rule keeps it.

    @param rules (list[Rule]): the rules in effect, outermost file first.
    @param path (str): the path relative to the root, with forward slashes.
    @param is_dir (bool): whether the path is a directory.
    @return (bool): True when the path is ignored.
    """
    verdict = False
    for rule in rules:
        if rule.dir_only and not is_dir:
            continue
        if rule.base:
            if not path.startswith(rule.base + "/"):
                continue
            local = path[len(rule.base) + 1 :]
        else:
            local = path
        if rule.pattern.fullmatch(local):
            verdict = not rule.negate
    return verdict
