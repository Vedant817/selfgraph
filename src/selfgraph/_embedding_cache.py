from __future__ import annotations

from array import array
from collections import OrderedDict
from collections.abc import Sequence


class EmbeddingCache:
    def __init__(self, max_bytes: int = 64 * 1024**2):
        self.max_bytes = max_bytes
        self.bytes_used = 0
        self._entries: OrderedDict[tuple[str, str], tuple[str, array[float], int]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: tuple[str, str], fingerprint: str, width: int) -> Sequence[float] | None:
        """Return a cached vector only if its text, model and width still match.

        @param key (tuple[str, str]): the namespace and entity id.
        @param fingerprint (str): the digest of the entity text and embedder model.
        @param width (int): the number of coordinates the query vector has.
        @return (Sequence[float] | None): the cached vector, when usable.
        """
        entry = self._entries.get(key)
        if entry is not None and entry[0] == fingerprint and len(entry[1]) == width:
            return entry[1]
        return None

    def put(self, key: tuple[str, str], fingerprint: str, vector: Sequence[float], *, evict: bool) -> None:
        """Keep a packed vector, charging for its coordinates, keys and entry overhead.

        @param key (tuple[str, str]): the namespace and entity id.
        @param fingerprint (str): the digest of the entity text and embedder model.
        @param vector (Sequence[float]): the full precision coordinates to cache.
        @param evict (bool): whether a newly embedded vector can displace existing entries.
        @return (None): nothing.
        """
        old = self._entries.pop(key, None)
        if old is not None:
            self.bytes_used -= old[2]
        charge = 8 * len(vector) + 4 * (len(key[0]) + len(key[1]) + len(fingerprint)) + 256
        if charge > self.max_bytes or (not evict and self.bytes_used + charge > self.max_bytes):
            return
        while self.bytes_used + charge > self.max_bytes:
            _, (_, _, removed) = self._entries.popitem(last=False)
            self.bytes_used -= removed
        self._entries[key] = fingerprint, array("d", vector), charge
        self.bytes_used += charge
