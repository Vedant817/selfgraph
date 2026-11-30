import pytest
from helpers import cli, fresh_graph, kuzu_main, make_store, mcp_session, run, unique_ns

from selfgraph import SyncSelfGraph, ValidationError
from selfgraph.resolution import find_entities

PEOPLE = [
    ("Ann Lee", "Person", ["Ann", "Annie"]),
    ("Ann", "Person", []),
    ("Ann", "Company", []),
    ("Jonathan Smithers", "Person", []),
    ("Project 12", "Project", []),
]


def graph(**kwargs):
    g = fresh_graph("find", **kwargs)
    for name, etype, aliases in PEOPLE:
        run(g.entities.create(name, etype, aliases=aliases))
    return g


def found(matches):
    return [(m.entity.id, m.score, m.matched) for m in matches]


class NoKeyTable:
    def __init__(self, store):
        self._store = store

    def __getattr__(self, name):
        if name == "entities_matching":
            raise AttributeError(name)
        return getattr(self._store, name)


def test_name_and_alias_matches_ignore_case_and_rank_by_id():
    g = graph()
    assert found(run(g.entities.find("ann"))) == [
        ("company:ann", 1.0, "name"),
        ("person:ann", 1.0, "name"),
        ("person:ann-lee", 1.0, "alias"),
    ]
    assert found(run(g.entities.find("  ANNIE "))) == [("person:ann-lee", 1.0, "alias")]
    assert found(run(g.entities.find("ann", limit=1))) == [("company:ann", 1.0, "name")]
    assert run(g.entities.find("Ann Le")) == []


def test_type_filter_matches_a_schema_alias():
    g = graph(schema={"entities": [{"name": "Person", "aliases": ["Human"]}, {"name": "Company"}, {"name": "Project"}]})
    assert [m.entity.id for m in run(g.entities.find("ann", type="person"))] == ["person:ann", "person:ann-lee"]
    assert [m.entity.id for m in run(g.entities.find("ann", type="Human"))] == ["person:ann", "person:ann-lee"]
    assert run(g.entities.find("ann", type="Place")) == []


def test_fuzzy_adds_similar_names_but_keeps_distinct_ones_apart():
    g = graph()
    assert run(g.entities.find("Jonathon Smithers")) == []
    (match,) = run(g.entities.find("Jonathon Smithers", fuzzy=True))
    assert (match.entity.id, match.matched) == ("person:jonathan-smithers", "similarity")
    assert 0.92 <= match.score < 1
    assert run(g.entities.find("Project 13", fuzzy=True)) == []
    assert found(run(g.entities.find("ann", fuzzy=True, type="Company"))) == [("company:ann", 1.0, "name")]


def test_deleted_entities_and_removed_keys_are_not_found():
    g = graph()
    run(g.entities.create("Gone", "Thing", aliases=["Ann"]))
    assert "thing:gone" in [m.entity.id for m in run(g.entities.find("ann"))]
    run(g.entities.delete("thing:gone"))
    assert "thing:gone" not in [m.entity.id for m in run(g.entities.find("ann"))]
    assert "thing:gone" not in [m.entity.id for m in run(g.entities.find("ann", fuzzy=True))]


def test_a_removed_alias_is_no_longer_found():
    g = graph()
    run(g.entities.update("person:ann-lee", remove_aliases=["Annie"]))
    assert run(g.entities.find("annie")) == []
    assert run(g.entities.find("annie", fuzzy=True)) == []


def test_a_store_without_a_key_table_scans_for_the_same_matches():
    g = graph()
    scanned = run(find_entities(NoKeyTable(g.store), g.namespace, "ann", type=None, fuzzy=False, limit=10))
    assert found(scanned) == found(run(g.entities.find("ann")))


def test_arguments_are_validated():
    g = graph()
    for call, message in (
        (g.entities.find(" "), "name cannot be empty"),
        (g.entities.find(5), "name must be a string, got number"),
        (g.entities.find("ann", limit=0), "limit must be >= 1, got 0"),
        (g.entities.find("ann", fuzzy="yes"), "fuzzy must be a boolean, got str"),
        (g.entities.find("ann", type=5), "type filter must be a string or None"),
        (g.entities.find("ann", depth=1), "unknown option .depth. for entities.find"),
    ):
        with pytest.raises(ValidationError, match=message):
            run(call)


def test_sync_client_finds_entities():
    with SyncSelfGraph(make_store(), namespace=unique_ns("find-sync")) as g:
        g.entities.create("Ann Lee", "Person", aliases=["Ann"])
        assert [m.entity.id for m in g.entities.find("ann")] == ["person:ann-lee"]


def test_cli_entity_find(capsys, tmp_path):
    g = graph()
    hits = cli(g, ["entity", "find", "ANN", "--type", "person"], capsys)
    assert [(m["entity"]["id"], m["matched"]) for m in hits] == [("person:ann", "name"), ("person:ann-lee", "alias")]
    assert cli(g, ["entity", "find", "ann", "--limit", "1"], capsys)[0]["entity"]["id"] == "company:ann"
    fuzzy = cli(g, ["entity", "find", "Jonathon Smithers", "--fuzzy"], capsys)
    assert [m["matched"] for m in fuzzy] == ["similarity"]
    assert kuzu_main(tmp_path, "entity", "find", "ann", "--limit", "0") == 2
    assert "limit must be >= 1, got 0" in capsys.readouterr().err


def test_mcp_find_entities():
    with mcp_session("find-mcp") as srv:
        run(srv.create_entity("Ann Lee", "Person", aliases=["Ann"]))
        run(srv.create_entity("Ann", "Company"))
        hits = run(srv.find_entities("ANN", type="person"))
        assert [(m["entity"]["id"], m["matched"]) for m in hits] == [("person:ann-lee", "alias")]
        assert len(run(srv.find_entities("Anne Lee", fuzzy=True, limit=1))) == 1
        with pytest.raises(ValidationError, match="name cannot be empty"):
            run(srv.find_entities(" "))
