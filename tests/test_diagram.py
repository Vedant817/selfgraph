from datetime import datetime, timezone

from helpers import fresh_graph, kuzu_main, run

from selfgraph import Entity, NeighborsResult, PathResult, Relation, neighbors_dot, neighbors_mermaid
from selfgraph.cli import build_parser, dispatch

T = datetime(2025, 1, 1, tzinfo=timezone.utc)
FACTS = {
    "entities": [
        {"type": "Person", "name": "Ada"},
        {"type": "Person", "name": "Bob"},
        {"type": "Machine", "name": "Engine"},
    ],
    "relations": [
        {"id": "relation:built", "from_entity": "person:ada", "type": "BUILT", "to_entity": "machine:engine"},
        {"id": "relation:knows", "from_entity": "person:bob", "type": "KNOWS", "to_entity": "person:ada"},
    ],
}
NEAR_MERMAID = """flowchart LR
    n0["Engine (Machine)"]
    n1["Ada (Person)"]
    n2["Bob (Person)"]
    n1 -->|"BUILT"| n0
    n2 -->|"KNOWS"| n1
    classDef start stroke-width:3px
    class n1 start"""
NEAR_DOT = """digraph {
    "n0" [label="Engine (Machine)"];
    "n1" [label="Ada (Person)", style=bold];
    "n2" [label="Bob (Person)"];
    "n1" -> "n0" [label="BUILT"];
    "n2" -> "n1" [label="KNOWS"];
}"""
PATH_MERMAID = """flowchart LR
    n0["Engine (Machine)"]
    n1["Ada (Person)"]
    n2["Bob (Person)"]
    n1 -->|"BUILT"| n0
    n2 -->|"KNOWS"| n1
    classDef start stroke-width:3px
    class n2 start
    classDef finish stroke-width:3px,stroke-dasharray:5 5
    class n0 finish"""
PATH_DOT = """digraph {
    "n0" [label="Engine (Machine)", peripheries=2];
    "n1" [label="Ada (Person)"];
    "n2" [label="Bob (Person)", style=bold];
    "n1" -> "n0" [label="BUILT"];
    "n2" -> "n1" [label="KNOWS"];
}"""


def entity(eid, name, etype="Thing"):
    return Entity(id=eid, type=etype, name=name, created_at=T, updated_at=T)


def graph():
    g = fresh_graph("diagram")
    run(g.insert.facts(FACTS))
    return g


def printed(g, argv, capsys):
    run(dispatch(g, build_parser().parse_args(argv)))
    return capsys.readouterr().out


def test_neighbors_render_as_mermaid_and_dot_in_id_order_with_the_start_marked():
    near = run(graph().neighbors("person:ada"))
    assert neighbors_mermaid(near) == NEAR_MERMAID
    assert neighbors_dot(near) == NEAR_DOT


def test_a_path_renders_its_steps_with_the_start_and_end_marked():
    g = graph()
    path = run(g.find_path("person:bob", "machine:engine"))
    assert neighbors_mermaid(path) == PATH_MERMAID
    assert neighbors_dot(path) == PATH_DOT
    lost = run(g.find_path("machine:engine", "person:bob", direction="out"))
    assert lost.found is False
    assert neighbors_dot(lost) == "\n".join(
        [
            "digraph {",
            '    "n0" [label="Engine (Machine)", style=bold];',
            '    "n1" [label="Bob (Person)", peripheries=2];',
            "}",
        ]
    )


def test_labels_escape_quotes_brackets_newlines_and_keep_unicode():
    odd = entity("thing:odd", 'A "q" [b] (c) {d} | #1 <i> & `t` \\ x\ny\rz')
    uni = entity("thing:uni", "Zoë 東京 🚀")
    rel = Relation(
        id="relation:r",
        revision=1,
        from_entity="thing:odd",
        type="SEES",
        to_entity="thing:uni",
        created_at=T,
        is_current=True,
    )
    result = NeighborsResult(start=odd, relations=[rel], neighbors=[{"entity": uni, "distance": 1}])
    assert neighbors_mermaid(result).splitlines()[1:3] == [
        '    n0["A #34;q#34; #91;b#93; #40;c#41; #123;d#125; #124; #35;1 #60;i#62; #38; #96;t#96; \\ x#10;y#13;z (Thing)"]',
        '    n1["Zoë 東京 🚀 (Thing)"]',
    ]
    assert neighbors_dot(result).splitlines()[1:3] == [
        '    "n0" [label="A \\"q\\" [b] (c) {d} | #1 <i> & `t` \\\\ x\\ny\\rz (Thing)", style=bold];',
        '    "n1" [label="Zoë 東京 🚀 (Thing)"];',
    ]


def test_empty_neighbors_render_the_start_alone_and_skip_relations_off_the_result():
    start = entity("thing:a", "a")
    stray = Relation(
        id="relation:x",
        revision=1,
        from_entity="thing:a",
        type="LINKS",
        to_entity="thing:z",
        created_at=T,
        is_current=True,
    )
    empty = NeighborsResult(start=start, relations=[stray])
    assert neighbors_mermaid(empty) == "\n".join(
        ["flowchart LR", '    n0["a (Thing)"]', "    classDef start stroke-width:3px", "    class n0 start"]
    )
    assert neighbors_dot(empty) == 'digraph {\n    "n0" [label="a (Thing)", style=bold];\n}'
    assert neighbors_dot(PathResult(start=start, end=start, found=True)) == "\n".join(
        ["digraph {", '    "n0" [label="a (Thing)", style=bold, peripheries=2];', "}"]
    )


def test_cli_prints_neighbors_and_path_as_json_mermaid_or_dot(capsys, tmp_path):
    g = graph()
    assert printed(g, ["neighbors", "person:ada", "--format", "mermaid"], capsys) == NEAR_MERMAID + "\n"
    assert printed(g, ["neighbors", "person:ada", "--format", "dot"], capsys) == NEAR_DOT + "\n"
    assert '"neighbors": [' in printed(g, ["neighbors", "person:ada", "--format", "json"], capsys)
    assert '"start": {' in printed(g, ["neighbors", "person:ada"], capsys)
    path = ["path", "person:bob", "machine:engine"]
    assert printed(g, [*path, "--format", "mermaid"], capsys) == PATH_MERMAID + "\n"
    assert printed(g, [*path, "--format", "dot"], capsys) == PATH_DOT + "\n"
    assert '"found": true' in printed(g, path, capsys)
    for command in (["neighbors", "thing:a"], ["path", "thing:a", "thing:b"]):
        assert kuzu_main(tmp_path, *command, "--format", "svg") == 2
        err = capsys.readouterr().err
        assert err.startswith("error[invalid_argument]: --format got 'svg'; choose from json, mermaid, dot")
        assert "field: format" in err
