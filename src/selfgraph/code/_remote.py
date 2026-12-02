from __future__ import annotations

import asyncio
import os
import re
import subprocess
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from ..errors import ValidationError
from ._files import MAX_ROOTS

__all__ = ["remote_name", "checked_source", "prepared_roots"]


def checked_source(root: str) -> str:
    """Resolve local repository URLs before any fetch.

    @param root (str): a source URL or path.
    @return (str): a checked canonical URL or the unchanged remote URL or local path.
    """
    if not isinstance(root, str) or not root.lower().startswith("file:"):
        return root
    try:
        url = urlsplit(root)
        if url.netloc not in ("", "localhost") or url.query or url.fragment:
            raise ValueError()
        source = os.path.realpath(unquote(url.path, errors="strict"), strict=True)
        base = os.path.realpath(os.getcwd())
        if not url.path or (source != base and not source.startswith(base.rstrip(os.sep) + os.sep)):
            raise ValueError()
        return Path(source).as_uri()
    except (OSError, ValueError):
        raise ValidationError(
            "local code repository must resolve inside the working directory", field="roots"
        ) from None


def remote_name(root: str) -> str | None:
    """Recognize a git URL and derive its repository name.

    @param root (str): a root.
    @return (str | None): its name or None for a local path.
    """
    if not isinstance(root, str):
        return None
    if root.lower().startswith("file:"):
        path = urlsplit(root).path
    elif re.match(r"^(?:https?|ssh|git)://", root):
        path = re.split(r"[?#]", root.split("://", 1)[1].partition("/")[2])[0]
    elif re.match(r"^[^/\s:]+@[^/\s:]+:.+", root):
        path = root.split(":", 1)[1]
    else:
        return None
    name = path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    if not name or name in (".", "..") or "\\" in name:
        raise ValidationError("remote code root must name a repository", field="roots")
    return name


@asynccontextmanager
async def prepared_roots(roots: list[str], ref: str | None) -> AsyncIterator[tuple[list[str], dict[str, str]]]:
    """Fetch remote roots for one run and always remove them.

    @param roots (list[str]): local paths or git URLs.
    @param ref (str | None): a branch, tag or commit.
    @return (AsyncIterator): checkout paths and their stable names.
    """
    if not roots or len(roots) > MAX_ROOTS:
        raise ValidationError(f"code index takes between 1 and {MAX_ROOTS} root directories, got {len(roots)}")
    if ref is not None and (not isinstance(ref, str) or not ref or ref.startswith("-") or "\x00" in ref):
        raise ValidationError("ref must be a non-empty git ref that does not start with '-'", field="ref")
    names = [remote_name(root) for root in roots]
    if ref is not None and not any(names):
        raise ValidationError("ref requires a remote code root", field="ref")
    async with AsyncExitStack() as stack:
        paths = list(roots)
        remote: dict[str, str] = {}
        for index, name in enumerate(names):
            if name is None:
                continue
            temp = stack.enter_context(TemporaryDirectory(prefix="selfgraph-code-"))
            path = os.path.join(temp, name)
            try:
                for args in (
                    ["init", "--quiet", path],
                    ["-C", path, "fetch", "--quiet", "--depth", "1", "--", roots[index], ref or "HEAD"],
                    ["-C", path, "checkout", "--quiet", "--detach", "FETCH_HEAD"],
                ):
                    await asyncio.to_thread(subprocess.run, ["git", *args], check=True, capture_output=True)
            except (OSError, subprocess.CalledProcessError):
                raise ValidationError(
                    "cannot fetch remote code root; install git and check the repository, ref, and git access",
                    field="roots",
                ) from None
            paths[index] = os.path.realpath(path)
            remote[paths[index]] = name
        yield paths, remote
