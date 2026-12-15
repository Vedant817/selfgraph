from __future__ import annotations

import asyncio
import contextlib
import glob
import hashlib
import json
import os
import secrets
import shlex
import socket
import subprocess
import sys
import time

from ..errors import STORE_SQLITE_HINT, StoreError, TransientError, on_path, setting_hint
from .hydradb import HydraDBStore

__all__ = ["LocalHydraDBStore", "node_port", "node_token", "on_path"]

IMAGE = "ghcr.io/hydra-db/hydradb:0.5.0"
_START_SECONDS = 60
_PULL_SECONDS = 600
_DOCKER_SECONDS = 120
_POLL_SECONDS = 0.25
_NOT_WRITABLE_MARKERS = (
    "notaleader",
    "forbiddenonreadonlydatabase",
    "no write service available",
    "databaseunavailable",
)
_LOCK_SECONDS = _START_SECONDS + 10
_PORT_MIN = 21000
_PORT_COUNT = 9000
_PORT_TRIES = 100
_NAME_IN_USE = "is already in use"
_HANDSHAKE = bytes.fromhex("6060b01700000405000000040000000000000000")
_NODE_ENV = {
    "CLOUD_PROVIDER": "local",
    "GRAPH_ALLOW_PLAINTEXT": "true",
    "GRAPH_NODE_LOG": "warn",
    "RUST_MIN_STACK": "33554432",
}
_LEASES = ("store", "graph", "data", "namespaces", "*", "graphs", "*", "_writer_leases", "*", "*")


def _container_name(port: int) -> str:
    """The Docker container name of a project's node on a port.

    @param port (int): the node's Bolt port.
    @return (str): the name.
    """
    return f"selfgraph-hydradb-{port}"


def _node_record(folder: str) -> dict:
    """The record of the node this project started, empty when it has none.

    @param folder (str): the project's HydraDB folder.
    @return (dict): the port, the pid or container, and started_at it holds, or nothing.
    """
    try:
        with open(os.path.join(folder, "node.json"), encoding="utf-8") as saved:
            record = json.load(saved)
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def _write_node(folder: str, port: int, pid: int | None = None, container: str | None = None) -> None:
    """Write the port, the started pid or container, and the time, to the project's node.json.

    @param folder (str): the project's HydraDB folder.
    @param port (int): the node's Bolt port.
    @param pid (int | None): the pid of the graph-node process SelfGraph started, or None.
    @param container (str | None): the Docker container SelfGraph started, or None.
    @return (None): nothing.
    """
    started_at = int(time.time()) if pid or container else None
    record = {"port": port, "pid": pid, "container": container, "started_at": started_at}
    path = os.path.join(folder, "node.json")
    draft = f"{path}.{secrets.token_hex(8)}"
    with open(draft, "w", encoding="utf-8") as out:
        json.dump(record, out, separators=(",", ":"))
    os.replace(draft, path)


def node_port(folder: str) -> int:
    """The Bolt port of a project's local HydraDB node: the one node.json holds, else derived from its folder.

    @param folder (str): the project's HydraDB folder.
    @return (int): a port from 21000 to 29999.
    """
    saved = _node_record(folder).get("port")
    if isinstance(saved, int):
        return saved
    return _PORT_MIN + int(hashlib.sha256(folder.encode("utf-8", "surrogateescape")).hexdigest()[:8], 16) % _PORT_COUNT


def node_token(folder: str) -> str:
    """Read the project's node token, first creating the folder, its store and cache directories, and the token.

    @param folder (str): the project's HydraDB folder.
    @return (str): the token the node checks.
    """
    for sub in ("store", "cache"):
        os.makedirs(os.path.join(folder, sub), mode=0o700, exist_ok=True)
    path = os.path.join(folder, "auth-token")
    if not os.path.exists(path):
        draft = f"{path}.{secrets.token_hex(8)}"
        with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
            out.write(secrets.token_hex(32) + "\n")
        with contextlib.suppress(FileExistsError):
            os.link(draft, path)
        os.remove(draft)
    with open(path, encoding="utf-8") as token:
        return token.read().strip()


def start_command(folder: str, port: int) -> list[str]:
    """The Docker command that starts the project's node with its data and token in the project's folder.

    @param folder (str): the project's HydraDB folder.
    @param port (int): the node's Bolt port.
    @return (list[str]): the command and its arguments.
    """
    user = ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
    env = {
        **_NODE_ENV,
        "LOCAL_PATH": "/data/store",
        "GRAPH_DATA_CACHE_DIR": "/data/cache",
        "GRAPH_AUTH_TOKEN_FILE": "/data/auth-token",
    }
    flags = [part for key, value in env.items() for part in ("-e", f"{key}={value}")]
    mount = 'type=bind,"src={}",dst=/data'.format(folder.replace('"', '""'))
    ports = ["-p", f"127.0.0.1:{port}:7687", "--mount", mount]
    return ["docker", "run", "-d", "--rm", "--name", _container_name(port), *user, *ports, *flags, IMAGE]


def start_line(folder: str, port: int) -> str:
    """The Docker command that starts the project's node, quoted for a POSIX shell.

    @param folder (str): the project's HydraDB folder.
    @param port (int): the node's Bolt port.
    @return (str): the command line.
    """
    return " ".join(shlex.quote(part) for part in start_command(folder, port))


def _listening(port: int) -> bool:
    """Whether a Bolt server answers a handshake on the port, which a container's port proxy alone does not.

    @param port (int): the port on 127.0.0.1.
    @return (bool): True once the server replies with its Bolt version.
    """
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=1) as bolt:
        bolt.sendall(_HANDSHAKE)
        return len(bolt.recv(4)) == 4
    return False


def _free(port: int) -> bool:
    """Whether nothing holds a port: no Bolt server answers on it and it can be bound on 127.0.0.1.

    @param port (int): the port on 127.0.0.1.
    @return (bool): True when the port is free.
    """
    if _listening(port):
        return False
    with contextlib.suppress(OSError), socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
        return True
    return False


def _free_port(folder: str, port: int) -> int | None:
    """The next free port after a project's own, saved as the port its node uses.

    @param folder (str): the project's HydraDB folder.
    @param port (int): the port another node holds.
    @return (int | None): the free port, or None when every port it tries is taken.
    """
    for step in range(1, _PORT_TRIES + 1):
        candidate = _PORT_MIN + (port - _PORT_MIN + step) % _PORT_COUNT
        if _free(candidate):
            _write_node(folder, candidate)
            return candidate
    return None


def _read_lock(path: str) -> str | None:
    """The text a start lock holds, or None when it cannot be read.

    @param path (str): the lock file.
    @return (str | None): the text, or None when the file is missing or unreadable.
    """
    with contextlib.suppress(OSError), open(path, encoding="utf-8") as held:
        return held.read()
    return None


def _claim(path: str) -> str | None:
    """Take the lock by linking a fully written file into place, unless another process holds it.

    The text goes to a draft file first, so no process ever reads a lock that is still being written.

    @param path (str): the lock file.
    @return (str | None): the text this process wrote, or None when the lock is already held.
    """
    mine = json.dumps({"pid": os.getpid(), "at": int(time.time())}, separators=(",", ":"))
    draft = f"{path}.{secrets.token_hex(8)}"
    with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as lock:
        lock.write(mine)
    try:
        os.link(draft, path)
    except FileExistsError:
        return None
    finally:
        os.remove(draft)
    return mine


def _aged(path: str) -> bool:
    """Whether a lock file's mtime is past the lock age limit.

    @param path (str): the lock file.
    @return (bool): True when the file is older than the limit.
    """
    with contextlib.suppress(OSError):
        return time.time() - os.stat(path).st_mtime > _LOCK_SECONDS
    return False


def _stale_lock(path: str) -> bool:
    """Whether the holder of a start lock is gone: the lock is past its age limit, or on POSIX its pid is dead.

    A lock that cannot be read or parsed is stale only once it is past the age limit, so a lock another
    process has yet to finish writing is never taken over.

    @param path (str): the lock file.
    @return (bool): True when the lock may be taken over.
    """
    text = _read_lock(path)
    if text is None:
        return False
    try:
        lock = json.loads(text)
        at, pid = int(lock["at"]), int(lock["pid"])
    except (ValueError, KeyError, TypeError):
        return _aged(path)
    if time.time() - at > _LOCK_SECONDS:
        return True
    if os.name != "posix":
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _take_lock(folder: str) -> str | None:
    """Take the project's start lock, taking over a lock whose holder is gone.

    A takeover moves the lock it judged stale aside, checks that the moved file is still the one it
    judged, and claims only then; a lock another process replaced in between goes back and stays held.

    @param folder (str): the project's HydraDB folder.
    @return (str | None): the text this process holds, else None while another process holds the lock.
    """
    path = os.path.join(folder, "node.lock")
    mine = _claim(path)
    if mine is not None:
        return mine
    judged = _read_lock(path)
    if judged is None or not _stale_lock(path):
        return None
    tomb = f"{path}.{secrets.token_hex(8)}.stale"
    try:
        os.rename(path, tomb)
    except OSError:
        return None
    try:
        if _read_lock(tomb) != judged:
            with contextlib.suppress(OSError):
                os.link(tomb, path)
            return None
    finally:
        with contextlib.suppress(OSError):
            os.remove(tomb)
    return _claim(path)


def _release_lock(folder: str, mine: str) -> None:
    """Remove the project's start lock while it still holds this process's own text, never raising.

    @param folder (str): the project's HydraDB folder.
    @param mine (str): the text this process wrote when it took the lock.
    @return (None): nothing.
    """
    path = os.path.join(folder, "node.lock")
    if _read_lock(path) != mine:
        return
    with contextlib.suppress(OSError):
        os.remove(path)


def _clear_leases(folder: str) -> None:
    """Delete the write leases a node stopped without a clean shutdown left, which a new node cannot take over.

    @param folder (str): the project's HydraDB folder.
    @return (None): nothing.
    """
    for lease in glob.glob(os.path.join(glob.escape(folder), *_LEASES)):
        with contextlib.suppress(OSError):
            os.remove(lease)


def _docker(args: list[str], out, seconds: int, address: str, check: bool = True) -> int:
    """Run one docker command with a time limit, its stderr going to the log.

    @param args (list[str]): the command and its arguments.
    @param out: the open log, or subprocess.DEVNULL, that takes the command's stdout.
    @param seconds (int): the time limit.
    @param address (str): the node's Bolt address, for the message.
    @param check (bool): raise StoreError when the command fails.
    @return (int): the exit status; raises StoreError with code store_not_started when the time limit passes, or
        when check is set and the command fails.
    """
    try:
        done = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.PIPE, timeout=seconds)
    except subprocess.TimeoutExpired:
        raise StoreError(
            f"`docker {args[1]}` did not finish within {seconds} seconds, so the HydraDB node for this project at "
            f"bolt://{address} did not start; check that Docker runs and can reach ghcr.io, then retry",
            code="store_not_started",
            field="store",
        ) from None
    if out is not subprocess.DEVNULL:
        out.write(done.stderr)
    if check and done.returncode:
        reason = " ".join(done.stderr.decode("utf-8", "replace").split()) or f"exit status {done.returncode}"
        raise StoreError(
            f"docker could not start the HydraDB node for this project at bolt://{address}: {reason}",
            code="store_not_started",
            field="store",
        )
    return done.returncode


def _launch(folder: str, port: int, log: str) -> bool:
    """Start the project's node in the background with graph-node from PATH, else with Docker, and record it.

    @param folder (str): the project's HydraDB folder.
    @param port (int): the node's Bolt port.
    @param log (str): the file that takes the launcher's output.
    @return (bool): False when neither graph-node nor docker is on PATH; raises StoreError when docker fails or times
        out.
    """
    address = f"127.0.0.1:{port}"
    env = {
        **_NODE_ENV,
        "LOCAL_PATH": os.path.join(folder, "store"),
        "GRAPH_DATA_CACHE_DIR": os.path.join(folder, "cache"),
        "GRAPH_AUTH_TOKEN_FILE": os.path.join(folder, "auth-token"),
        "GRAPH_BOLT_ADDR": address,
        "GRAPH_ADVERTISED_BOLT_ADDR": address,
        "GRAPH_HTTP_ADDR": "127.0.0.1:0",
        "GRAPH_ADMIN_ADDR": "127.0.0.1:0",
    }
    node, docker = on_path("graph-node"), on_path("docker")
    if node is None and docker is None:
        return False
    print(
        f"selfgraph: starting this project's HydraDB node with {'graph-node' if node else 'docker'} at bolt://{address}",
        file=sys.stderr,
        flush=True,
    )
    with open(log, "ab") as out:
        if node is not None:
            started = subprocess.Popen(
                [node],
                env={**os.environ, **env},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                start_new_session=True,
            )
            _write_node(folder, port, pid=started.pid)
        elif docker is not None:
            if _docker([docker, "image", "inspect", IMAGE], subprocess.DEVNULL, _DOCKER_SECONDS, address, False):
                print("selfgraph: pulling HydraDB image (~180 MB), first run only", file=sys.stderr, flush=True)
                _docker([docker, "pull", IMAGE], out, _PULL_SECONDS, address)
            run = [docker, *start_command(folder, port)[1:]]
            try:
                done = subprocess.run(
                    run, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.PIPE, timeout=_DOCKER_SECONDS
                )
            except subprocess.TimeoutExpired:
                raise StoreError(
                    f"`docker {run[1]}` did not finish within {_DOCKER_SECONDS} seconds, so the HydraDB node for this "
                    f"project at bolt://{address} did not start; check that Docker runs and can reach ghcr.io, "
                    "then retry",
                    code="store_not_started",
                    field="store",
                ) from None
            out.write(done.stderr)
            reason = " ".join(done.stderr.decode("utf-8", "replace").split()) or f"exit status {done.returncode}"
            if done.returncode and _NAME_IN_USE not in reason:
                raise StoreError(
                    f"docker could not start the HydraDB node for this project at bolt://{address}: {reason}",
                    code="store_not_started",
                    field="store",
                )
            _write_node(folder, port, container=_container_name(port))
    return True


def _starting_up(exc: StoreError) -> bool:
    """Whether a write probe failure looks like a node still coming up rather than a real error.

    @param exc (StoreError): the failure the probe raised.
    @return (bool): True while the node plausibly still starts accepting writes.
    """
    if isinstance(exc, TransientError) or exc.code == "store_unreachable":
        return True
    texts = [str(exc).lower()]
    cause = exc.__cause__
    if cause is not None:
        texts.append(str(cause).lower())
        code = getattr(cause, "code", None)
        if code is not None:
            texts.append(str(code).lower())
    return any(marker in text for marker in _NOT_WRITABLE_MARKERS for text in texts)


def ensure_node(folder: str, port: int, start: bool = False) -> bool:
    """Find the project's node listening on its port, else, when allowed, start it and wait until it listens.

    @param folder (str): the project's HydraDB folder.
    @param port (int): the node's Bolt port.
    @param start (bool): start a missing node with graph-node or Docker, as the start_local setting (on by default)
        asks.
    @return (bool): True when this call started the node, False when it was already listening; raises StoreError
        with code store_not_started when no node can be found or started.
    """
    if _listening(port):
        return False
    _clear_leases(folder)
    uri, log = f"bolt://127.0.0.1:{port}", os.path.join(folder, "node.log")
    command = start_line(folder, port)
    if not start:
        raise StoreError(
            f"no HydraDB node is running for this project at {uri} and start_local is off; start it with: {command}, "
            f"or turn on {setting_hint('start_local')} to let SelfGraph start it with graph-node or docker",
            code="store_not_started",
            field="store",
        )
    deadline = time.monotonic() + _START_SECONDS
    held = _take_lock(folder)
    while held is None and not _listening(port) and time.monotonic() < deadline:
        time.sleep(_POLL_SECONDS)
        held = _take_lock(folder)
    if held is not None:
        try:
            if _listening(port):
                return False
            if not _launch(folder, port, log):
                raise StoreError(
                    f"no HydraDB node is running for this project at {uri}, and neither graph-node nor docker is on "
                    f"PATH to start one; install Docker (https://docs.docker.com/get-docker/) and retry, or use a "
                    f"SQLite file instead: {STORE_SQLITE_HINT}",
                    code="store_not_started",
                    field="store",
                )
            while time.monotonic() < deadline:
                if _listening(port):
                    return True
                time.sleep(_POLL_SECONDS)
        finally:
            _release_lock(folder, held)
    if _listening(port):
        return False
    raise StoreError(
        f"the HydraDB node for this project did not listen at {uri} within {_START_SECONDS} seconds; see {log!r}",
        code="store_not_started",
        field="store",
    )


class LocalHydraDBStore(HydraDBStore):
    def __init__(self, folder: str, *, database: str | None = None, start: bool = False) -> None:
        """A HydraDB store on this project's local node, which initialize finds, or starts when allowed.

        @param folder (str): the project's HydraDB folder, holding the token and the node's data.
        @param database (str | None): the database, default "default".
        @param start (bool): start a missing node with graph-node or Docker.
        """
        self.folder, self.port, self.start = folder, node_port(folder), start
        self.database = database
        super().__init__(f"bolt://127.0.0.1:{self.port}", auth=node_token(folder), database=database)

    def _rejected(self, exc: BaseException) -> StoreError:
        """The error for a node on this project's port that rejects its token, naming the node SelfGraph started.

        @param exc (BaseException): the store_auth_failed error the node raised.
        @return (StoreError): the store_not_started error to raise in its place.
        """
        saved = _node_record(self.folder)
        pid = saved.get("pid") if saved.get("port") == self.port else None
        node = (
            f"a node SelfGraph started for this project is the graph-node process with pid {pid}"
            if pid
            else f"a node SelfGraph started with docker is the container {_container_name(self.port)}"
        )
        return StoreError(
            f"the node at bolt://127.0.0.1:{self.port} rejected this project's token, so another project's "
            f"HydraDB node or another Bolt service holds port {self.port}; stop it ({node}), then start this "
            f"project's node with: {start_line(self.folder, self.port)}",
            code="store_not_started",
            field="store",
        )

    async def _move(self, port: int) -> None:
        """Reconnect to another port of this project's node, started there.

        @param port (int): the free port the project's node moves to.
        @return (None): nothing.
        """
        await self._driver.close()
        self.port = port
        super().__init__(f"bolt://127.0.0.1:{port}", auth=node_token(self.folder), database=self.database)
        await asyncio.to_thread(ensure_node, self.folder, port, True)

    async def initialize(self) -> None:
        """Find or start the project's node, check it as HydraDBStore does, and wait until it accepts writes.

        @return (None): nothing; raises StoreError when no node is found or started, another node holds the port,
            or the node does not accept writes within _START_SECONDS.
        """
        uri, log = f"bolt://127.0.0.1:{self.port}", os.path.join(self.folder, "node.log")
        started = await asyncio.to_thread(ensure_node, self.folder, self.port, self.start)
        deadline = time.monotonic() + _START_SECONDS
        wait_for_writes = started or self.start
        initialized = False
        moved = False
        while True:
            try:
                if not initialized:
                    await super().initialize()
                    initialized = True
                if not wait_for_writes:
                    return
                await self._probe_write()
                return
            except StoreError as exc:
                if exc.code == "store_auth_failed":
                    if not self.start or moved or (on_path("graph-node") is None and on_path("docker") is None):
                        raise self._rejected(exc) from exc
                    free = await asyncio.to_thread(_free_port, self.folder, self.port)
                    if free is None:
                        raise self._rejected(exc) from exc
                    await self._move(free)
                    moved = True
                    uri, log = f"bolt://127.0.0.1:{self.port}", os.path.join(self.folder, "node.log")
                    started, wait_for_writes, initialized = True, True, False
                    deadline = time.monotonic() + _START_SECONDS
                    continue
                if not wait_for_writes or not _starting_up(exc):
                    raise
                if time.monotonic() >= deadline:
                    raise StoreError(
                        f"the HydraDB node for this project at {uri} did not accept writes within "
                        f"{_START_SECONDS} seconds; see {log!r}",
                        code="store_not_started",
                        field="store",
                    ) from exc
                await asyncio.sleep(_POLL_SECONDS)
