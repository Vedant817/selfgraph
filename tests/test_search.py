import json
from datetime import datetime, timezone

import pytest
from helpers import fresh_graph, json_file, kuzu_main, mcp_session, run

from selfgraph import ValidationError, ids

SIGNATURE = {"signature": "def chargeCard(card)", "path": "billing/cards.py"}
CODE = [
    {"id": "function:billing.chargecard", "type": "Function", "name": "chargeCard", "properties": SIGNATURE},
    {"id": "function:billing.charge_card", "type": "Function", "name": "charge_card"},
    {"id": "file:billing", "type": "File", "name": "billing/cards.py"},
]


class Reranker:
    async def score(self, query, texts):
        return [len(t) for t in texts]


def code_graph(**kwargs):
    g = fresh_graph("search", **kwargs)
    run(g.insert.facts({"entities": CODE}))
    for source in ("note", "copy"):
        run(g.insert.text("Ann charges every card on Monday.", source_id=source))
    return g


def hits(result):
    return [(h.kind, h.id, h.matched) for h in result.hits]


def test_cli_and_mcp_search_print_the_hits(tmp_path, capsys):
    assert kuzu_main(tmp_path, "insert", "facts", json_file(tmp_path, "code.json", {"entities": CODE})) == 0
    capsys.readouterr()
    assert kuzu_main(tmp_path, "search", "charge", "card", "--kind", "entity", "--type", "Function", "--k", "1") == 0
    assert [(h["id"], h["passage"]) for h in json.loads(capsys.readouterr().out)["hits"]] == [
        ("function:billing.charge_card", None)
    ]
    with mcp_session("search") as srv:
        run(srv.insert_facts({"entities": CODE}))
        out = run(srv.search("chargeCard", kinds=["entity"], k=1))
    assert [h["id"] for h in out["hits"]] == ["function:billing.chargecard"]


def test_search_ranks_entities_and_passages_with_code_aware_words():
    g = code_graph()
    found = run(g.search("charge card", types=["function", "File"]))
    assert found.tiers == {"seeds": "bm25", "rerank": "off"}
    entities = [("entity", "function:billing.charge_card", ["card", "charge"])]
    entities += [("entity", "function:billing.chargecard", ["card", "charge"]), ("entity", "file:billing", ["card"])]
    assert [h for h in hits(found) if h[0] == "entity"] == entities
    [passage] = [h for h in found.hits if h.kind == "passage"]
    assert (passage.entity, found.hits[0].passage, passage.matched) == (None, None, ["card", "charge"])
    assert passage.passage.text == "Ann charges every card on Monday."
    versions = {s: ids.source_version_id(s, ids.content_hash(passage.passage.text.encode())) for s in ("note", "copy")}
    assert (
        passage.id
        == min(ids.chunk_id(sv, 0) for sv in versions.values())
        == f"{passage.passage.source_version}:chunk:0"
    )
    assert versions[passage.passage.source_id] == passage.passage.source_version
    assert [h.score for h in found.hits] == sorted((h.score for h in found.hits), reverse=True)
    assert hits(run(g.search("chargeCard", kinds=["entity"])))[:2] == [
        ("entity", "function:billing.chargecard", ["card", "charge", "chargecard"]),
        ("entity", "function:billing.charge_card", ["card", "charge"]),
    ]
    assert hits(run(g.search("cards.py", types=["function"], k=1))) == [
        ("entity", "function:billing.chargecard", ["cards", "py"])
    ]
    assert [h.kind for h in run(g.search("charge card", kinds=["passage"])).hits] == ["passage"]


def test_search_reranks_the_hits_on_one_scale():
    g = code_graph(reranker=Reranker())
    custom = run(g.search("charge card"))
    assert (custom.tiers["rerank"], custom.hits[0].id) == ("custom", "function:billing.chargecard")
    off, lexical = (run(g.search("Monday charges", rerank=tier)) for tier in ("off", "lexical"))
    assert lexical.tiers == {"seeds": "bm25", "rerank": "lexical"}
    assert sorted(h.id for h in lexical.hits) == sorted(h.id for h in off.hits)
    assert [h.score for h in lexical.hits] == sorted((h.score for h in lexical.hits), reverse=True)
    assert {h.id: h.score for h in lexical.hits} != {h.id: h.score for h in off.hits}


def test_search_reads_the_graph_as_of_a_time_and_skips_replaced_passages():
    g = fresh_graph("search")
    run(g.insert.text("Ann paints murals.", source_id="note"))
    before = datetime.now(timezone.utc)
    run(g.insert.text("Ann paints portraits.", source_id="note", replace_source=True))
    run(g.insert.facts({"entities": [{"type": "Style", "name": "Mural Painting"}]}))
    assert [h.passage.text for h in run(g.search("paints", kinds=["passage"])).hits] == ["Ann paints portraits."]
    then = run(g.search("murals", known_at=before))
    assert [h.passage.text for h in then.hits if h.passage] == ["Ann paints murals."]
    assert "style:mural-painting" not in [h.id for h in then.hits]
    assert "style:mural-painting" in [h.id for h in run(g.search("murals")).hits]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"query": " "}, "query cannot be empty"),
        ({"query": "a", "kinds": []}, "kinds must name at least one kind"),
        ({"query": "a", "kinds": ["edge"]}, "kinds must be entity or passage, got 'edge'"),
        ({"query": "a", "types": []}, "types must name at least one type"),
        ({"query": "a", "k": 0}, "k must be >= 1, got 0"),
    ],
)
def test_search_validates_its_arguments(kwargs, message):
    with pytest.raises(ValidationError, match=message):
        run(fresh_graph("search").search(**kwargs))
