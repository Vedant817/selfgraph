from pathlib import Path

from helpers import fresh_graph, run

FIXTURE = Path(__file__).parent / "fixtures" / "code-tables"


def test_table_mappings_and_exact_accesses(tmp_path):
    import shutil

    root = tmp_path / "app"
    shutil.copytree(FIXTURE, root)
    graph = fresh_graph("code-tables")
    run(graph.code.index(root))
    tables = run(graph.entities.list(type="Table")).items
    assert sorted(t.name for t in tables) == [
        "Log",
        "accounts",
        "entries",
        "events",
        "items",
        "jobs",
        "notes",
        "records",
        "shadows",
    ]
    maps = run(graph.relations.list(type="MAPS")).items
    reads = run(graph.relations.list(type="READS")).items
    writes = run(graph.relations.list(type="WRITES")).items
    assert len(maps) == 9
    assert len(reads) == 6
    assert len(writes) == 5
    assert all(r.from_entity.endswith((":read", ":use", ":list_accounts")) for r in reads + writes)
    assert [e.name for e in run(graph.entities.list(type="Endpoint")).items] == ["GET /accounts"]
    [exposed] = run(graph.relations.list(type="EXPOSES")).items
    assert exposed.from_entity == "function:models.py:list_accounts"
    [request] = run(graph.relations.list(type="REQUESTS")).items
    assert request.from_entity == "function:models.ts:use"
    assert request.to_entity == exposed.to_entity
    entry = next(r for r in writes if r.to_entity == "table:models.py:entry")
    assert len(entry.properties["lines"]) == 2
    evidence = run(graph.relations.evidence(entry.id)).items
    assert len(evidence) == 2
    for ev in evidence:
        text = (root / ev.source_id).read_text()
        assert text[ev.start_offset : ev.end_offset] == ev.quote
    assert all(f.status == "unchanged" for f in run(graph.code.index(root)).files)
    (root / "models.py").write_text("class Account: pass\nclass Entry: pass\nclass Plain: pass\n")
    result = run(graph.code.index(root))
    assert "use.py" in [f.path for f in result.files if f.status == "updated"]
    assert not any(r.to_entity.startswith("table:models.py:") for r in run(graph.relations.list(type="READS")).items)
