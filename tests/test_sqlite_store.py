import sqlite3
import threading

import pytest
from helpers import AB_FACTS, run

from selfgraph import SelfGraph, SQLiteStore
from selfgraph.errors import StoreError, TransientError


def test_sqlite_store_persists_a_graph_across_reopen(tmp_path):
    path = str(tmp_path / "graph.sqlite")
    g = SelfGraph(store=SQLiteStore(path), namespace="sq")
    run(g.initialize())
    run(g.insert.facts(AB_FACTS))
    run(g.close())
    again = SelfGraph(store=SQLiteStore(path), namespace="sq")
    run(again.initialize())
    assert run(again.entities.get("t:a")).name == "A"
    assert run(again.relations.get("relation:ab")).to_entity == "t:b"
    assert [r.id for r in run(again.neighbors("t:a")).relations] == ["relation:ab"]
    run(again.close())


def test_sqlite_store_rolls_back_a_failed_transaction_and_refuses_cypher():
    store = SQLiteStore(":memory:")
    run(store.initialize())

    async def fail():
        async with store.transaction() as tx:
            await tx.upsert_node("ns", "Entity", "x:y", {"id": "x:y", "ns": "ns"})
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        run(fail())
    assert run(store.get_node("ns", "Entity", "x:y")) is None
    with pytest.raises(StoreError) as exc:
        run(store.run_cypher("RETURN 1"))
    assert exc.value.code == "unsupported_read"
    with pytest.raises(StoreError) as exc:
        SQLiteStore("bolt://localhost:7687")
    assert (exc.value.code, exc.value.field) == ("invalid_setting", "uri")
    run(store.close())


def _lock(store):
    store._conn.execute("PRAGMA busy_timeout = 0")
    holder = sqlite3.connect(store.path, isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    return holder


def test_sqlite_store_maps_a_locked_database_to_a_retryable_write_conflict(tmp_path):
    path = str(tmp_path / "graph.sqlite")
    store = SQLiteStore(path)
    run(store.initialize())
    holder = _lock(store)
    with pytest.raises(TransientError) as exc:
        run(store.upsert_node("ns", "Entity", "x:y", {"id": "x:y", "ns": "ns"}))
    assert exc.value.code == "write_conflict"
    assert path in str(exc.value)
    assert exc.value.hint.startswith("A concurrent write conflicted")
    holder.rollback()
    holder.close()
    run(store.close())


def test_sqlite_store_write_retries_until_another_writer_releases_the_lock(tmp_path):
    g = SelfGraph(store=SQLiteStore(str(tmp_path / "graph.sqlite")), namespace="sq")
    run(g.initialize())
    holder = _lock(g.store)
    release = threading.Timer(0.1, holder.rollback)
    release.start()
    run(g.insert.facts(AB_FACTS))
    release.join()
    holder.close()
    assert run(g.entities.get("t:a")).name == "A"
    run(g.close())
