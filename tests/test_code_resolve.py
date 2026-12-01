import shutil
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
RESOLVED = [
    ("CALLS", "method:py/basic/a.py:widget.run", "function:py/basic/a.py:helper"),
    ("CONSTRUCTS", "method:py/basic/a.py:service.__init__", "class:py/basic/a.py:widget"),
    ("CONSTRUCTS", "function:py/basic/main.py:main", "class:py/basic/a.py:widget"),
    ("CALLS", "function:py/basic/main.py:main", "function:py/basic/a.py:helper"),
    ("CALLS", "function:py/basic/main.py:nested", "function:py/basic/main.py:nested.helper"),
    ("IMPORTS", "file:py/basic/main.py", "file:py/basic/a.py"),
    ("IMPORTS", "file:py/basic/main.py", "file:py/basic/b/util.py"),
    ("CALLS", "function:py/pkg/user.py:main", "function:py/pkg/impl.py:run"),
    ("IMPORTS", "file:py/pkg/user.py", "file:py/pkg/db.py"),
    ("IMPORTS", "file:py/pkg/__init__.py", "file:py/pkg/impl.py"),
    ("IMPORTS", "file:ts/app.ts", "file:ts/lib/widget.ts"),
    ("IMPORTS", "file:ts/app.ts", "file:ts/lib/helpers.ts"),
    ("REEXPORTS", "file:ts/lib/index.ts", "file:ts/lib/widget.ts"),
    ("REEXPORTS", "file:ts/lib/index.ts", "file:ts/lib/helpers.ts"),
    ("CONSTRUCTS", "function:ts/app.ts:main", "class:ts/lib/widget.ts:widget"),
    ("CALLS", "function:ts/app.ts:main", "function:ts/lib/widget.ts:make"),
    ("CALLS", "function:js/main.js:total", "function:js/math.js:add"),
]
MEMBERS = [
    ("CALLS", "method:py/basic/a.py:widget.run", "method:py/basic/a.py:widget.render", "member"),
    ("CALLS", "function:py/basic/main.py:main", "function:py/basic/b/util.py:tweak", "import"),
    ("CALLS", "function:py/pkg/user.py:main", "function:py/pkg/db.py:history", "import"),
    ("EXTENDS", "class:py/inherit/dog.py:dog", "class:py/inherit/base.py:animal", "import"),
    ("CALLS", "method:py/inherit/dog.py:dog.bark", "method:py/inherit/base.py:animal.speak", "member"),
    ("IMPLEMENTS", "class:ts/app.ts:service", "interface:ts/app.ts:runner", "scope"),
    ("CALLS", "function:ts/app.ts:main", "function:ts/lib/helpers.ts:helper", "import"),
    ("CALLS", "method:ts/lib/widget.ts:widget.run", "method:ts/lib/widget.ts:widget.render", "member"),
]
FLOWS = [
    ("method:py/basic/a.py:service.go", "method:py/basic/a.py:widget.run"),
    ("function:py/basic/main.py:main", "method:py/basic/a.py:widget.run"),
    ("function:py/basic/main.py:handle", "method:py/basic/a.py:widget.render"),
    ("function:py/flow/app.py:run", "method:py/flow/factory.py:engine.start"),
    ("method:py/flow/app.py:service.go", "method:py/flow/factory.py:engine.start"),
    ("function:py/flow/typed.py:narrow", "method:py/flow/typed.py:item.run"),
    ("method:ts/app.ts:service.run", "method:ts/lib/widget.ts:widget.run"),
    ("method:ts/app.ts:service.run", "method:ts/lib/widget.ts:widget.render"),
    ("function:ts/app.ts:main", "method:ts/lib/widget.ts:widget.run"),
    ("function:ts/app.ts:main", "method:ts/app.ts:service.run"),
]
AMBIGUOUS = (
    "class A:\n    def go(self):\n        return 1\n\n\nclass B:\n    def go(self):\n        return 2\n\n\n"
    "def pick(flag):\n    x = A()\n    if flag:\n        x = B()\n    return x.go()\n\n\n"
    "def alias():\n    f = pick\n    return f(True)\n"
)
JAVA = "class Base {\n  void ping() {}\n}\n\nclass Box extends Base {\n  void a() {\n    b();\n    ping();\n  }\n\n  void b() {}\n}\n"
SUPER = (
    "class A {\n  hi(): number {\n    return 1;\n  }\n}\n\nclass B extends A {\n  constructor() {\n    super();\n  }\n\n"
    "  hi(): number {\n    return super.hi() + this.hi();\n  }\n}\n"
)
HERITAGE = (
    "interface Store {\n  open(): void;\n  close(): void;\n}\n\nclass Base {\n  open(): void {}\n}\n\n"
    "class Disk extends Base implements Store {\n  open(): void {\n    super.open();\n  }\n\n"
    "  close(): void {\n    super.close();\n  }\n}\n\nclass Memory implements Store {\n  constructor() {\n"
    "    super();\n  }\n\n  open(): void {}\n\n  close(): void {}\n}\n"
)
REFUSED = [
    "function:py/basic/main.py:mystery",
    "function:py/basic/main.py:save_all",
    "function:py/basic/main.py:shadowed",
    "function:ts/app.ts:untyped",
]


def relations(g) -> list:
    """List a graph's current relations.

    @param g (SelfGraph): the graph.
    @return (list[Relation]): the relations.
    """

    async def collect():
        return [r async for r in g.relations.iterate()]

    return run(collect())


def test_receivers_resolve_through_the_types_variables_fields_and_returns_hold():
    g = fresh_graph("code-flow")
    run(g.code.index(str(RESOLVE)))
    by_key = {(r.from_entity, r.to_entity): r.properties for r in relations(g) if r.type == "CALLS"}
    assert [e for e in FLOWS if by_key.get(e, {}).get("resolution") != "member"] == []
    loop = by_key["function:py/flow/typed.py:process", "method:py/flow/typed.py:item.run"]
    assert loop == {"lines": [11, 14, 15], "resolution": "member"}


def test_a_variable_whose_bindings_disagree_stays_a_call_site(tmp_path):
    (tmp_path / "m.py").write_text(AMBIGUOUS, encoding="utf-8")
    g = fresh_graph("code-flow-ambiguous")
    run(g.code.index(str(tmp_path)))
    calls = {(r.from_entity, r.to_entity, r.properties["resolution"]) for r in relations(g) if r.type == "CALLS"}
    assert calls == {("function:m.py:alias", "function:m.py:pick", "scope")}


def test_super_calls_follow_class_bases_and_never_the_interfaces_a_class_implements(tmp_path):
    (tmp_path / "store.ts").write_text(HERITAGE, encoding="utf-8")
    g = fresh_graph("code-members-super")
    run(g.code.index(str(tmp_path)))
    rows = relations(g)
    resolved = {
        (r.type, r.from_entity, r.to_entity, r.properties["resolution"]) for r in rows if "resolution" in r.properties
    }
    assert resolved == {
        ("EXTENDS", "class:store.ts:disk", "class:store.ts:base", "scope"),
        ("IMPLEMENTS", "class:store.ts:disk", "interface:store.ts:store", "scope"),
        ("IMPLEMENTS", "class:store.ts:memory", "interface:store.ts:store", "scope"),
        ("CALLS", "method:store.ts:disk.open", "method:store.ts:base.open", "member"),
    }
    assert {(r.from_entity, r.to_entity) for r in rows if r.type == "CALL_SITE"} == {
        ("method:store.ts:disk.open", "callsite:store.ts:super.open"),
        ("method:store.ts:disk.close", "callsite:store.ts:super.close"),
        ("method:store.ts:memory.constructor", "callsite:store.ts:super"),
    }


def test_member_calls_and_bases_resolve_through_the_types_their_receivers_name():
    g = fresh_graph("code-members")
    run(g.code.index(str(RESOLVE)))
    by_key = {(r.type, r.from_entity, r.to_entity): r.properties for r in relations(g)}
    assert [e for e in MEMBERS if by_key.get(e[:3], {}).get("resolution") != e[3]] == []
    assert by_key["IMPLEMENTS", "class:ts/app.ts:service", "interface:ts/app.ts:runner"] == {
        "lines": [9],
        "resolution": "scope",
    }


def test_implicit_members_and_super_calls_resolve_through_the_enclosing_class(tmp_path):
    pytest.importorskip("tree_sitter_java")
    (tmp_path / "Box.java").write_text(JAVA, encoding="utf-8")
    (tmp_path / "sup.ts").write_text(SUPER, encoding="utf-8")
    g = fresh_graph("code-members-implicit")
    run(g.code.index(str(tmp_path)))
    resolved = {
        (r.type, r.from_entity, r.to_entity, r.properties["resolution"])
        for r in relations(g)
        if "resolution" in r.properties
    }
    assert resolved == {
        ("EXTENDS", "class:box.java:box", "class:box.java:base", "scope"),
        ("CALLS", "method:box.java:box.a", "method:box.java:box.b", "member"),
        ("CALLS", "method:box.java:box.a", "method:box.java:base.ping", "member"),
        ("EXTENDS", "class:sup.ts:b", "class:sup.ts:a", "scope"),
        ("CONSTRUCTS", "method:sup.ts:b.constructor", "class:sup.ts:a", "member"),
        ("CALLS", "method:sup.ts:b.hi", "method:sup.ts:a.hi", "member"),
        ("CALLS", "method:sup.ts:b.hi", "method:sup.ts:b.hi", "member"),
    }


def test_changing_a_callee_re_resolves_its_callers_and_deleting_it_retires_their_edges(tmp_path):
    root = tmp_path / "proj"
    shutil.copytree(RESOLVE / "py" / "basic", root)
    g = fresh_graph("code-reresolve")
    run(g.code.index(str(root)))
    call = ("CALLS", "function:main.py:main", "function:a.py:helper")
    assert call in {(r.type, r.from_entity, r.to_entity) for r in relations(g)}
    a = root / "a.py"
    a.write_text(a.read_text("utf-8").replace("def helper", "def adjust"), "utf-8")
    result = run(g.code.index(str(root)))
    assert {f.path: f.status for f in result.files if f.status != "unchanged"} == {
        "a.py": "updated",
        "main.py": "updated",
    }
    main = next(f for f in result.files if f.path == "main.py")
    assert main.source_diff is not None and len(main.source_diff.retired) == 1
    assert call not in {(r.type, r.from_entity, r.to_entity) for r in relations(g)}
    a.unlink()
    result = run(g.code.index(str(root)))
    assert {f.path: f.status for f in result.files if f.status != "unchanged"} == {
        "a.py": "removed",
        "main.py": "updated",
    }
    assert not [r for r in relations(g) if r.to_entity.startswith(("file:a.py", "class:a.py", "function:a.py"))]
    assert {f.status for f in run(g.code.index(str(root))).files} == {"unchanged"}


def test_calls_and_imports_resolve_across_files_through_imports():
    g = fresh_graph("code-scope")
    result = run(g.code.index(str(RESOLVE)))
    assert not [w for w in result.warnings if w.code == "placeholder_created"]
    assert not run(g.entities.get("function:js/math.js:add")).placeholder
    rows = relations(g)
    by_key = {(r.type, r.from_entity, r.to_entity): r.properties for r in rows}
    assert [edge for edge in RESOLVED if edge not in by_key] == []
    assert [e for e in by_key if e[0] in ("CALLS", "CONSTRUCTS") and e[1] in REFUSED] == []
    assert by_key["CALLS", "function:py/basic/main.py:main", "function:py/basic/a.py:helper"] == {
        "lines": [7],
        "resolution": "import",
    }
    assert by_key["IMPORTS", "file:js/main.js", "file:js/math.js"] == {"lines": [1, 2], "resolution": "path"}
    assert {p["resolution"] for p in by_key.values() if "resolution" in p} == {"scope", "import", "path", "member"}
    sites = {r.to_entity for r in rows if r.type == "CALL_SITE"}
    assert {"callsite:py/basic/a.py:helper", "callsite:py/basic/main.py:thing.run"} <= sites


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
