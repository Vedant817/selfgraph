import asyncio
import logging
import random
import sqlite3
import threading
import time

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


def _lock(store, busy_ms=0):
    store._conn.execute(f"PRAGMA busy_timeout = {busy_ms}")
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


def test_sqlite_write_waits_for_another_writer_once_and_names_the_file(tmp_path):
    path = str(tmp_path / "graph.sqlite")
    g = SelfGraph(store=SQLiteStore(path), namespace="sq")
    run(g.initialize())
    holder = _lock(g.store, 200)
    started = time.monotonic()
    with pytest.raises(TransientError) as exc:
        run(g.entities.create("Bob", "Person"))
    assert time.monotonic() - started < 1
    assert (exc.value.code, str(exc.value)) == (
        "write_conflict",
        f"SQLite database {path!r} is locked by another writer",
    )
    holder.rollback()
    holder.close()
    holder = _lock(g.store, 5000)
    release = threading.Timer(0.1, holder.rollback)
    release.start()
    run(g.insert.facts(AB_FACTS))
    release.join()
    holder.close()
    assert run(g.entities.get("t:a")).name == "A"
    run(g.close())


def test_sqlite_store_serializes_writers_on_separate_store_objects_without_warning(tmp_path, caplog):
    path = str(tmp_path / "graph.sqlite")
    schema = {
        "entities": [{"name": "Person"}, {"name": "Company"}],
        "relations": [{"type": "WORKS_AT", "from": {"types": ["Person"], "max_count": 1}}],
    }
    graphs = [
        SelfGraph(store=SQLiteStore(path), namespace="sq", schema=schema, contradiction="supersede") for _ in range(2)
    ]
    companies = [{"type": "Company", "name": f"C{i}"} for i in range(8)]

    async def writers():
        await graphs[0].insert.facts({"entities": [{"type": "Person", "name": "Ann"}, *companies]})
        await asyncio.gather(
            *(graphs[i % 2].relations.create("person:ann", "WORKS_AT", f"company:c{i}") for i in range(8)),
            *(graphs[i % 2].entities.update("person:ann", aliases=[f"ann{i}"]) for i in range(8)),
        )

    with caplog.at_level(logging.WARNING, logger="selfgraph"):
        run(writers())
    assert not [r for r in caplog.records if "isolates writes" in r.getMessage()]
    assert len(run(graphs[1].relations.list()).items) == 1
    assert len(run(graphs[1].entities.get("person:ann")).aliases) == 8
    for g in graphs:
        run(g.close())


def test_sqlite_store_serves_a_read_while_a_large_write_runs(tmp_path):
    g = SelfGraph(store=SQLiteStore(str(tmp_path / "graph.sqlite")), namespace="sq")
    run(g.insert.facts({"entities": [{"type": "Person", "name": "P0"}]}))
    people = [{"type": "Person", "name": f"P{i}"} for i in range(1, 2001)]
    knows = [{"from_entity": f"person:p{i}", "type": "KNOWS", "to_entity": f"person:p{i + 1}"} for i in range(1, 2000)]

    async def read_during_write():
        write = asyncio.create_task(g.insert.facts({"entities": people, "relations": knows}))
        await asyncio.sleep(0)
        read = await g.entities.get("person:p0")
        return read.name, write.done(), len((await write).relations)

    assert run(read_during_write()) == ("P0", False, 1999)
    run(g.close())


def test_sqlite_store_cancelled_while_waiting_to_begin_leaves_no_open_transaction(tmp_path):
    path = str(tmp_path / "graph.sqlite")
    g = SelfGraph(store=SQLiteStore(path), namespace="sq")
    run(g.initialize())
    holder = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    release = threading.Timer(0.5, holder.commit)
    release.start()

    async def cancel_then_write():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(g.insert.facts({"entities": [{"type": "Person", "name": "A"}]}), 0.1)
        await asyncio.sleep(0.6)
        await g.insert.facts({"entities": [{"type": "Person", "name": "B"}]})
        return g.store._conn.in_transaction

    assert run(cancel_then_write()) is False
    release.join()
    holder.close()
    run(g.close())
    again = SelfGraph(store=SQLiteStore(path), namespace="sq")
    assert run(again.entities.get("person:b")).name == "B"
    run(again.close())


def test_sqlite_store_cancelled_while_its_commit_is_queued_still_commits(tmp_path):
    path = str(tmp_path / "graph.sqlite")
    store = SQLiteStore(path)
    run(store.initialize())
    gate = threading.Event()

    async def cancel_before_commit():
        async def write():
            async with store.transaction() as tx:
                await tx.upsert_node("ns", "Entity", "x:y", {"id": "x:y", "ns": "ns"})
                store._worker.submit(gate.wait)

        task = asyncio.create_task(write())
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.sleep(0.05)
        gate.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        return store._conn.in_transaction

    assert run(cancel_before_commit()) is False
    run(store.close())
    again = SQLiteStore(path)
    assert run(again.get_node("ns", "Entity", "x:y")) is not None
    run(again.close())


def test_sqlite_edge_versions_reads_many_ids_like_one_read_per_id():
    rng = random.Random(7)
    store = SQLiteStore(":memory:")
    g = SelfGraph(store=store, namespace="ev")
    run(g.initialize())
    people = [{"type": "Person", "name": f"P{i}"} for i in range(5)]
    run(g.insert.facts({"entities": people}))
    for round_ in range(4):
        rels = [
            {
                "from_entity": f"person:p{rng.randrange(5)}",
                "type": rng.choice(["KNOWS", "LIKES"]),
                "to_entity": f"person:p{rng.randrange(5)}",
                "properties": {"round": rng.choice([0, round_])},
            }
            for _ in range(6)
        ]
        run(g.insert.facts({"relations": rels}))
    edges = run(store.match_edges("ev", from_label="Entity", limit=10_000))
    ids = sorted({e["props"]["id"] for e in edges} | {"relation:missing"})
    rng.shuffle(ids)
    expected = [edge for rid in ids for edge in run(store.list_edge_versions("ev", rid))]
    assert any(len(run(store.list_edge_versions("ev", rid))) > 1 for rid in ids)
    assert run(store.edge_versions("ev", "Entity", "Entity", ids)) == expected
    assert run(store.edge_versions("ev", None, None, ids)) == expected
    assert run(store.edge_versions("ev", "Source", "Entity", ids)) == []
    assert run(store.edge_versions("ev", None, None, [])) == []
    assert run(store.edge_versions("ev", None, None, [str(i) for i in range(257)])) is None
    run(g.close())
