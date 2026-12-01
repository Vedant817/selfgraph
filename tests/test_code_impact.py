from pathlib import Path

import pytest
from helpers import cli, fresh_graph, kuzu_main, make_store, mcp_session, run, unique_ns

from selfgraph import NotFoundError, SyncSelfGraph, ValidationError
from selfgraph.code._languages import LANGUAGES

FIXTURE = Path(__file__).parent / "fixtures" / "code"
CALLS = [
    ("a", "b", "CALLS"),
    ("b", "c", "CALLS"),
    ("c", "d", "CALLS"),
    ("d", "e", "CALLS"),
    ("e", "f", "CONSTRUCTS"),
    ("a", "c", "CALLS"),
    ("g", "a", "USES"),
]


def facts():
    return {
        "entities": [{"type": "Function", "name": n} for n in "abcdefg"],
        "relations": [
            {
                "id": f"relation:{a}{b}",
                "from_entity": f"function:{a}",
                "type": t,
                "to_entity": f"function:{b}",
                "event_time": "2031-01-01" if (a, b) == ("a", "c") else "2020-01-01",
            }
            for a, b, t in CALLS
        ],
    }


def graph():
    g = fresh_graph("impact")
    run(g.insert.facts(facts()))
    return g


def reached(result):
    return [(r.entity.id, r.distance, r.via.id) for r in result.reached]


def test_impact_follows_calls_past_four_hops_both_ways():
    g = graph()
    callers = run(g.code.impact("Function:F"))
    assert callers.start.id == "function:f"
    assert reached(callers) == [
        ("function:e", 1, "relation:ef"),
        ("function:d", 2, "relation:de"),
        ("function:c", 3, "relation:cd"),
        ("function:a", 4, "relation:ac"),
        ("function:b", 4, "relation:bc"),
    ]
    assert callers.truncated is False
    callees = run(g.code.impact("function:a", direction="out"))
    assert reached(callees) == [
        ("function:b", 1, "relation:ab"),
        ("function:c", 1, "relation:ac"),
        ("function:d", 2, "relation:cd"),
        ("function:e", 3, "relation:de"),
        ("function:f", 4, "relation:ef"),
    ]


def test_impact_types_depth_limit_and_as_of():
    g = graph()
    assert reached(run(g.code.impact("function:c", types=["uses", "calls"]))) == [
        ("function:a", 1, "relation:ac"),
        ("function:b", 1, "relation:bc"),
        ("function:g", 2, "relation:ga"),
    ]
    assert [r[0] for r in reached(run(g.code.impact("function:a", direction="out", max_depth=2)))] == [
        "function:b",
        "function:c",
        "function:d",
    ]
    cut = run(g.code.impact("function:a", direction="out", limit=3))
    assert ([r[0] for r in reached(cut)], cut.truncated) == (["function:b", "function:c", "function:d"], True)
    then = run(g.code.impact("function:a", direction="out", as_of="2025-01-01"))
    assert reached(then)[:2] == [("function:b", 1, "relation:ab"), ("function:c", 2, "relation:bc")]


def test_impact_rejects_bad_arguments():
    g = graph()
    with pytest.raises(NotFoundError):
        run(g.code.impact("function:zed"))
    for call, message in (
        (g.code.impact("function:a", direction="both"), "direction must be one of in, out, got 'both'"),
        (g.code.impact("function:a", max_depth=0), "max_depth must be >= 1, got 0"),
        (g.code.impact("function:a", limit=0), "limit must be >= 1, got 0"),
        (g.code.impact("function:a", types=[]), "types must name at least one relation type"),
    ):
        with pytest.raises(ValidationError, match=message):
            run(call)


def test_impact_on_an_indexed_codebase():
    pytest.importorskip(LANGUAGES["python"]["grammar"]["module"])
    g = fresh_graph("impact-code")
    run(g.code.index(str(FIXTURE), languages=["python"]))
    callers = run(g.code.impact("function:app/models.py:format_name"))
    assert reached(callers)[2][:2] == ("method:app/main.py:service.run", 2)
    assert {r[0] for r in reached(callers)} == {
        "function:app/main.py:main",
        "method:app/models.py:user.greet",
        "method:app/main.py:service.run",
    }


def test_impact_from_the_sync_client_cli_and_mcp(capsys, tmp_path):
    with SyncSelfGraph(make_store(), namespace=unique_ns("impact-sync")) as s:
        s.insert.facts(facts())
        assert [r.entity.id for r in s.code.impact("function:b", direction="out").reached][:1] == ["function:c"]
    g = graph()
    out = cli(g, ["code", "impact", "function:a", "--out", "--depth", "1"], capsys)
    assert [(r["entity"]["id"], r["via"]["id"]) for r in out["reached"]] == [
        ("function:b", "relation:ab"),
        ("function:c", "relation:ac"),
    ]
    assert kuzu_main(tmp_path, "code", "impact", "function:a", "--depth", "0") == 2
    assert "max_depth must be >= 1, got 0" in capsys.readouterr().err
    with mcp_session("impact-mcp") as srv:
        run(srv.insert_facts(facts()))
        result = run(srv.code_impact("function:c", max_depth=1))
        assert [r["entity"]["id"] for r in result["reached"]] == ["function:a", "function:b"]
        assert srv._annotations("code_impact") == {"readOnlyHint": True}
