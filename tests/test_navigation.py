import pytest
from helpers import cli, employment_graph, fresh_graph, instant, kuzu_main, make_store, mcp_session, run, unique_ns

from selfgraph import NotFoundError, SyncSelfGraph, ValidationError

LINKS = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"), ("d", "e"), ("f", "a")]


def facts():
    return {
        "entities": [{"type": "Thing", "name": n} for n in "abcdef"],
        "relations": [
            *(
                {"id": f"relation:{a}{b}", "from_entity": f"thing:{a}", "type": "LINKS", "to_entity": f"thing:{b}"}
                for a, b in LINKS
            ),
            {"id": "relation:owns", "from_entity": "thing:a", "type": "OWNS", "to_entity": "thing:b"},
        ],
    }


def graph(**kwargs):
    g = fresh_graph("nav", **kwargs)
    run(g.insert.facts(facts()))
    return g


def reached(result):
    return [(n.entity.id, n.distance) for n in result.neighbors]


def test_neighbors_by_depth_and_direction():
    g = graph()
    one = run(g.neighbors("thing:a"))
    assert one.start.id == "thing:a"
    assert reached(one) == [("thing:b", 1), ("thing:c", 1), ("thing:f", 1)]
    assert [r.id for r in one.relations] == ["relation:ab", "relation:ac", "relation:fa", "relation:owns"]
    assert one.truncated is False
    out = run(g.neighbors("thing:a", depth=2, direction="out"))
    assert reached(out) == [("thing:b", 1), ("thing:c", 1), ("thing:d", 2)]
    impact = run(g.neighbors("thing:d", depth=3, direction="in"))
    assert reached(impact) == [("thing:b", 1), ("thing:c", 1), ("thing:a", 2), ("thing:f", 3)]
    assert reached(run(g.neighbors("thing:e", depth=4, direction="out"))) == []


def test_neighbors_follow_only_the_given_types():
    g = graph(schema={"relations": [{"type": "OWNS", "aliases": ["HOLDS"]}, {"type": "LINKS"}]})
    owned = run(g.neighbors("thing:a", depth=3, types=["owns"]))
    assert reached(owned) == [("thing:b", 1)]
    assert [r.id for r in owned.relations] == ["relation:owns"]
    assert reached(run(g.neighbors("thing:a", types=["holds"]))) == [("thing:b", 1)]
    assert len(run(g.neighbors("thing:a", depth=3, types=["Links", "owns"])).neighbors) == 5


def test_limit_keeps_the_nearest_and_reports_truncation():
    g = graph()
    cut = run(g.neighbors("thing:a", depth=4, limit=3))
    assert reached(cut) == [("thing:b", 1), ("thing:c", 1), ("thing:f", 1)]
    assert cut.truncated is True
    assert all(r.from_entity != "thing:d" and r.to_entity != "thing:d" for r in cut.relations)
    whole = run(g.neighbors("thing:a", depth=4, limit=5))
    assert [e for e, _ in reached(whole)] == ["thing:b", "thing:c", "thing:f", "thing:d", "thing:e"]
    assert whole.truncated is False


def test_as_of_walks_the_relations_valid_then():
    g = employment_graph("nav", contradiction="supersede")
    run(g.relations.create("person:ann", "WORKS_AT", "company:acme"))
    before = instant()
    run(g.relations.create("person:ann", "WORKS_AT", "company:globex"))
    after = instant()
    assert reached(run(g.neighbors("person:ann", as_of=before))) == [("company:acme", 1)]
    assert reached(run(g.neighbors("person:ann", as_of=after))) == [("company:globex", 1)]
    assert reached(run(g.neighbors("person:ann"))) == [("company:globex", 1)]
    assert reached(run(g.neighbors("person:ann", known_at=before))) == [("company:acme", 1)]


def test_missing_and_deleted_entities():
    g = graph()
    with pytest.raises(NotFoundError, match="Entity 'thing:zed' does not exist"):
        run(g.neighbors("thing:zed"))
    run(g.entities.delete("thing:d"))
    assert reached(run(g.neighbors("thing:b", depth=4, direction="out"))) == []
    with pytest.raises(NotFoundError):
        run(g.neighbors("thing:d"))


def test_arguments_are_validated():
    g = graph()
    for call, message in (
        (g.neighbors("thing:a", depth=0), "depth must be between 1 and 4, got 0"),
        (g.neighbors("thing:a", depth=True), "depth must be an integer"),
        (g.neighbors("thing:a", direction="up"), "direction must be one of out, in, both, got 'up'"),
        (g.neighbors("thing:a", types="LINKS"), "types must be a list of strings"),
        (g.neighbors("thing:a", types=[]), "types must name at least one relation type"),
        (g.neighbors("thing:a", limit=0), "limit must be >= 1, got 0"),
        (g.neighbors("a"), "entity id must be 'type:name'"),
    ):
        with pytest.raises(ValidationError, match=message):
            run(call)


def test_sync_client_navigates():
    with SyncSelfGraph(make_store(), namespace=unique_ns("nav-sync")) as g:
        g.insert.facts(facts())
        assert [n.entity.id for n in g.neighbors("thing:d", direction="in").neighbors] == ["thing:b", "thing:c"]


def test_cli_neighbors(capsys, tmp_path):
    g = graph()
    near = cli(g, ["neighbors", "thing:a", "--depth", "2", "--direction", "out", "--type", "links"], capsys)
    assert [(n["entity"]["id"], n["distance"]) for n in near["neighbors"]] == [
        ("thing:b", 1),
        ("thing:c", 1),
        ("thing:d", 2),
    ]
    assert near["truncated"] is False
    assert cli(g, ["neighbors", "thing:a", "--depth", "4", "--limit", "1"], capsys)["truncated"] is True
    assert kuzu_main(tmp_path, "neighbors", "thing:zed") == 1
    assert "error[not_found]: Entity 'thing:zed' does not exist" in capsys.readouterr().err
    assert kuzu_main(tmp_path, "neighbors", "thing:a", "--depth", "9") == 2
    assert "depth must be between 1 and 4, got 9" in capsys.readouterr().err


def test_mcp_neighbors():
    with mcp_session("nav-mcp") as srv:
        run(srv.insert_facts(facts()))
        near = run(srv.neighbors("thing:a", depth=2, direction="in"))
        assert [n["entity"]["id"] for n in near["neighbors"]] == ["thing:f"]
        with pytest.raises(NotFoundError):
            run(srv.neighbors("thing:zed"))
        with pytest.raises(ValidationError, match="invalid known_at"):
            run(srv.neighbors("thing:a", known_at="later"))
