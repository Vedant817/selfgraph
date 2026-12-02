from __future__ import annotations

import asyncio
import os
import re
import stat
import subprocess
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from ..errors import ValidationError
from ._files import MAX_ROOTS

__all__ = ["remote_name", "checked_source", "prepared_roots"]

_SCHEME = re.compile(r"^(?:https?|ssh|git)://", re.IGNORECASE)
_HARDENING = ["-c", "core.hooksPath=/dev/null", "-c", "init.templateDir="]


def _git_env() -> dict[str, str]:
    """Build a git environment that ignores external config and transport rewrites.

    @return (dict[str, str]): the process environment with system and global config disabled.
    """
    return {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}


def _inside(path: str, base: str) -> bool:
    """Report whether a real path is the working directory or sits under it.

    @param path (str): a real path.
    @param base (str): the real working directory.
    @return (bool): True when path is base or a descendant of base.
    """
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def _local_git_dir(source: str) -> str:
    """Resolve the git directory a fetch from a local repository directory would use.

    @param source (str): the real path of a local repository directory.
    @return (str): the real git directory, following a .git gitfile or symlink.
    """
    marker = os.path.join(source, ".git")
    try:
        info = os.lstat(marker)
    except OSError:
        return source
    if stat.S_ISREG(info.st_mode):
        line = (Path(marker).read_text(encoding="utf-8", errors="strict").splitlines() or [""])[0].strip()
        if line.startswith("gitdir:"):
            target = line[len("gitdir:") :].strip()
            if not os.path.isabs(target):
                target = os.path.join(source, target)
            return os.path.realpath(target, strict=True)
    return os.path.realpath(marker, strict=True)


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
        if not url.path or (source != base and not _inside(source, base)):
            raise ValueError()
        if not _inside(_local_git_dir(source), base):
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
    elif _SCHEME.match(root):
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
            transport = (
                ["-c", "protocol.file.allow=always"]
                if roots[index].lower().startswith("file:")
                else ["-c", "protocol.file.allow=never", "-c", "protocol.ext.allow=never"]
            )
            try:
                for opts, args in (
                    (_HARDENING, ["init", "--quiet", path]),
                    (
                        _HARDENING + transport,
                        ["-C", path, "fetch", "--quiet", "--depth", "1", "--", roots[index], ref or "HEAD"],
                    ),
                    (_HARDENING, ["-C", path, "checkout", "--quiet", "--detach", "FETCH_HEAD"]),
                ):
                    await asyncio.to_thread(
                        subprocess.run, ["git", *opts, *args], check=True, capture_output=True, env=_git_env()
                    )
            except (OSError, subprocess.CalledProcessError):
                raise ValidationError(
                    "cannot fetch remote code root; install git and check the repository, ref, and git access",
                    field="roots",
                ) from None
            paths[index] = os.path.realpath(path)
            remote[paths[index]] = name
        yield paths, remote
