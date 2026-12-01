import importlib.util

import pytest
from helpers import cli, fresh_graph, mcp_session, run

from selfgraph import ValidationError

PEOPLE = [
    {"type": "Person", "name": "Ada Lovelace", "external_ids": {"crm": "1"}},
    {"type": "Person", "name": "Augusta King", "external_ids": {"crm": "1"}},
    {"type": "Person", "name": "Jonathan Smithers"},
    {"type": "Person", "name": "Jonathon Smithers"},
]
FACTS = {
    "entities": [
        *PEOPLE,
        {"type": "Company", "name": "Initech", "external_ids": {"crm": "7"}},
        {"type": "Company", "name": "Initech Systems", "aliases": ["Initech"]},
        {"type": "Company", "name": "Initrode", "external_ids": {"crm": "7"}},
        {"type": "Product", "name": "Initech"},
        {"type": "Place", "name": "New York", "aliases": ["NYC"]},
        {"type": "Place", "name": "Big Apple", "aliases": ["nyc"]},
        {"type": "Project", "name": "Project 12"},
        {"type": "Project", "name": "Project 13"},
    ],
    "relations": [{"from_entity": "person:ada-lovelace", "type": "VISITED", "to_entity": "place:nyc"}],
}
INITECH = ["company:initech", "company:initech-systems", "company:initrode"]
ADA = ["person:ada-lovelace", "person:augusta-king"]
SMITHERS = ["person:jonathan-smithers", "person:jonathon-smithers"]
NYC = ["place:big-apple", "place:new-york"]


def _graph(**kwargs):
    g = fresh_graph("dupes", resolver="exact", **kwargs)
    run(g.insert.facts(FACTS, placeholders=True))
    return g


def _groups(g, **kwargs):
    return [(d.entities, d.reason, round(d.confidence, 4)) for d in run(g.maintenance.duplicate_entities(**kwargs))]


def test_duplicate_entities_groups_pairs_the_default_resolver_would_merge():
    g = _graph()
    assert run(g.entities.get("place:nyc")).placeholder
    assert _groups(g) == [
        (INITECH, "external_id", 1.0),
        (ADA, "external_id", 1.0),
        (SMITHERS, "similarity", 0.9765),
        (NYC, "alias", 0.95),
    ]
    assert _groups(g, limit=1) == [(INITECH, "external_id", 1.0)]
    assert _groups(g, type="PERSON", threshold=1) == [(ADA, "external_id", 1.0)]
    assert _groups(g, threshold=0.5, type="project") == []


def test_duplicate_entities_follows_schema_type_compatibility_and_feeds_merge():
    schema = {"entities": [{"name": "Org"}, {"name": "Company", "parent": "Org"}, {"name": "Person"}]}
    g = fresh_graph("dupes", schema=schema, resolver="exact")
    entities = [
        {"type": "Org", "name": "Acme", "external_ids": {"t": "1"}},
        {"type": "Company", "name": "Acme Widgets", "external_ids": {"t": "1"}},
        {"type": "Person", "name": "Acme", "external_ids": {"t": "1"}},
    ]
    run(g.insert.facts({"entities": entities}))
    pair = ["company:acme-widgets", "org:acme"]
    assert _groups(g) == _groups(g, type="company") == [(pair, "external_id", 1.0)]
    assert _groups(g, type="Person") == []
    run(g.entities.merge("org:acme", "company:acme-widgets"))
    assert _groups(g) == []


@pytest.mark.parametrize(
    "kwargs, field",
    [({"threshold": 0}, None), ({"threshold": 1.5}, None), ({"threshold": True}, None), ({"limit": 0}, "limit")],
)
def test_duplicate_entities_validates_threshold_and_limit(kwargs, field):
    g = fresh_graph("dupes")
    with pytest.raises(ValidationError) as exc:
        run(g.maintenance.duplicate_entities(**kwargs))
    assert exc.value.field == field


def test_cli_duplicate_entities(capsys):
    g = _graph()
    out = cli(g, ["maintenance", "duplicate-entities", "--type", "person", "--threshold", "1", "--limit", "5"], capsys)
    assert out == [{"entities": ADA, "reason": "external_id", "confidence": 1.0}]


@pytest.mark.skipif(importlib.util.find_spec("mcp") is None, reason="mcp is not installed")
def test_mcp_duplicate_entities_is_read_only():
    with mcp_session("dupesmcp") as srv:
        run(srv.insert_facts({"entities": PEOPLE}, resolver="exact"))
        res = run(srv.maintenance_duplicate_entities(type="Person", limit=1))
        assert res == [{"entities": ADA, "reason": "external_id", "confidence": 1.0}]
        tools = {t.name: t.annotations for t in run(srv.build_server().list_tools())}
        assert tools["maintenance_duplicate_entities"].model_dump(by_alias=True)["readOnlyHint"] is True
