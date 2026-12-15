import random
from contextlib import suppress

from helpers import fresh_graph, run

from selfgraph import SelfGraph, _ops, retrieval

WORDS = ["card", "cards", "charge", "charging", "ann", "acme", "billing", "x", "q", "río", "東京", "payments", "pay"]
TYPES = ["Person", "Company", "Function"]


def _name(rng):
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 3)))


def _entity(rng, i):
    entity = {"type": rng.choice(TYPES), "name": f"{_name(rng)} {i}" if rng.random() < 0.8 else rng.choice(WORDS)}
    if rng.random() < 0.3:
        entity["aliases"] = [_name(rng)]
    if rng.random() < 0.3:
        entity["properties"] = {"note": _name(rng), "size": rng.randint(1, 9)}
    return entity


async def _reads(g, rng):
    out = []
    for _ in range(4):
        query = _name(rng)
        out.append((await g.search(query, k=5)).model_dump())
        out.append((await g.search(query, types=[rng.choice(TYPES)], kinds=["entity"], k=3)).model_dump())
        out.append((await g.retrieve(query, k=4, depth=1)).model_dump())
        out.append((await g.search(query, as_of="2999-01-01")).model_dump())
    return out


async def _compare(g, rng, monkeypatch):
    state = rng.getstate()
    cached = await _reads(g, rng)
    rng.setstate(state)
    with monkeypatch.context() as m:
        m.setattr(retrieval, "_seed_index", _no_index)
        streamed = await _reads(g, rng)
    assert cached == streamed


async def _no_index(graph, ns):
    return None


def test_seed_index_matches_the_full_scan_across_writes(monkeypatch):
    rng = random.Random(7)
    g = fresh_graph("seedindex", resolver="exact")
    other = SelfGraph(store=g.store, namespace=g.namespace, resolver="exact")

    async def check():
        entities = [_entity(rng, i) for i in range(60)]
        await g.insert.facts({"entities": entities})
        ids = [e.id for e in (await g.entities.list(limit=100)).items]
        relations = [{"from_entity": rng.choice(ids), "type": "KNOWS", "to_entity": rng.choice(ids)} for _ in range(40)]
        await g.insert.facts({"relations": relations})
        await _compare(g, rng, monkeypatch)
        before = (await g.search("charge card")).model_dump()
        await g.entities.update(ids[0], name="charge card billing", aliases=["acme pay"])
        await other.insert.facts({"entities": [_entity(rng, i) for i in range(60, 70)]})
        await _compare(g, rng, monkeypatch)
        await other.entities.delete(ids[1])
        await g.entities.merge(ids[2], ids[3])
        await _compare(g, rng, monkeypatch)
        await other.entities.update(ids[4], properties={"note": "río 東京 payments"})
        await _compare(g, rng, monkeypatch)
        assert (await g.search("charge card")).model_dump() != before

    run(check())


def test_seed_index_reads_entities_once_per_write(monkeypatch):
    g = fresh_graph("seedonce", resolver="exact")
    other = SelfGraph(store=g.store, namespace=g.namespace, resolver="exact")
    scans = []
    scan = _ops.scan_nodes

    def counted(runner, ns, label, *args, **kwargs):
        if label == "Entity":
            scans.append(label)
        return scan(runner, ns, label, *args, **kwargs)

    monkeypatch.setattr(_ops, "scan_nodes", counted)

    async def check():
        await g.insert.facts({"entities": [{"type": "Person", "name": "Ann"}, {"type": "Company", "name": "Acme"}]})
        first = await g.search("ann")
        await g.retrieve("acme")
        await g.search("acme", types=["Company"])
        assert len(scans) == 1
        hit = first.hits[0].entity
        hit.aliases.append("changed")
        assert (await g.search("ann")).hits[0].entity.aliases == []
        await other.insert.facts({"entities": [{"type": "Person", "name": "Annie Ann"}]})
        assert [h.id for h in (await g.search("ann")).hits] == ["person:ann", "person:annie-ann"]
        assert len(scans) == 2

    run(check())


def test_seed_index_sees_a_write_cut_off_after_its_data(monkeypatch):
    g = fresh_graph("seedcut", resolver="exact")
    other = SelfGraph(store=g.store, namespace=g.namespace, resolver="exact")

    async def cut(*args, **kwargs):
        raise RuntimeError("cut off")

    async def check():
        await g.insert.facts({"entities": [{"type": "Person", "name": "Ann"}]})
        assert await _ops.write_generation(g.store, g.namespace) is not None
        assert (await g.search("zeb")).hits == []
        with monkeypatch.context() as m:
            m.setattr(g.store, "create_edges", cut)
            with suppress(RuntimeError):
                await other.insert.facts(
                    {
                        "entities": [{"type": "Person", "name": "Zeb"}, {"type": "Person", "name": "Bob"}],
                        "relations": [{"from_entity": "person:zeb", "type": "KNOWS", "to_entity": "person:bob"}],
                    }
                )
        fresh = SelfGraph(store=g.store, namespace=g.namespace, resolver="exact")
        assert (await g.search("zeb")).model_dump() == (await fresh.search("zeb")).model_dump()

    run(check())


def test_drop_namespace_removes_the_write_tokens():
    g = fresh_graph("seeddrop", resolver="exact")
    other = SelfGraph(store=g.store, namespace=g.namespace, resolver="exact")

    async def check():
        await g.insert.facts({"entities": [{"type": "Person", "name": "Ann"}]})
        assert [h.id for h in (await g.search("ann")).hits] == ["person:ann"]
        assert await g.store.match_nodes(g.namespace, "WriteGeneration") != []
        await other.drop_namespace()
        assert await g.store.match_nodes(g.namespace, "WriteGeneration") == []
        assert (await g.search("ann")).hits == []

    run(check())
