from pathlib import Path

import pytest
from helpers import fresh_graph, run

pytest.importorskip("tree_sitter_python")
pytest.importorskip("tree_sitter_typescript")

RESOLVE = Path(__file__).parent / "fixtures" / "code-resolve"
NESTED = (
    "def helper():\n    return 1\n\n\ndef outer():\n    def helper():\n        return 2\n\n    return helper()\n\n\n"
    "def run(helper, service):\n    service.save()\n    return helper()\n"
)
TYPED = (
    "function helper(): number {\n  return 1;\n}\nclass Box {}\nexport function make(run: () => void): Box {\n"
    "  const inner = () => helper();\n  run();\n  inner();\n  return new Box();\n}\n"
)


def relations(g) -> list:
    """List a graph's current relations.

    @param g (SelfGraph): the graph.
    @return (list[Relation]): the relations.
    """

    async def collect():
        return [r async for r in g.relations.iterate()]

    return run(collect())


def test_plain_calls_link_to_the_declaration_in_scope_as_calls_and_constructs():
    g = fresh_graph("code-scope")
    run(g.code.index(str(RESOLVE)))
    rows = relations(g)
    resolved = {(r.type, r.from_entity, r.to_entity): r.properties for r in rows if r.type in ("CALLS", "CONSTRUCTS")}
    assert resolved == {
        ("CALLS", "method:py/basic/a.py:widget.run", "function:py/basic/a.py:helper"): {
            "lines": [7],
            "resolution": "scope",
        },
        ("CONSTRUCTS", "method:py/basic/a.py:service.__init__", "class:py/basic/a.py:widget"): {
            "lines": [15],
            "resolution": "scope",
        },
    }
    sites = {r.to_entity for r in rows if r.type == "CALL_SITE"}
    assert {"callsite:py/basic/a.py:helper", "callsite:py/basic/a.py:self.widget.run"} <= sites


def test_nested_names_win_and_variables_or_receivers_stay_call_sites(tmp_path):
    (tmp_path / "m.py").write_text(NESTED, encoding="utf-8")
    (tmp_path / "web.ts").write_text(TYPED, encoding="utf-8")
    g = fresh_graph("code-scope-nested")
    run(g.code.index(str(tmp_path)))
    rows = relations(g)
    resolved = {
        (r.type, r.from_entity, r.to_entity, r.properties["resolution"]) for r in rows if "resolution" in r.properties
    }
    assert resolved == {
        ("CALLS", "function:m.py:outer", "function:m.py:outer.helper", "scope"),
        ("CALLS", "function:web.ts:make.inner", "function:web.ts:helper", "scope"),
        ("CALLS", "function:web.ts:make", "function:web.ts:make.inner", "scope"),
        ("CONSTRUCTS", "function:web.ts:make", "class:web.ts:box", "scope"),
    }
    assert {r.to_entity for r in rows if r.type == "CALL_SITE" and r.from_entity == "function:m.py:run"} == {
        "callsite:m.py:service.save",
        "callsite:m.py:helper",
    }
