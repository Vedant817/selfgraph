import pytest
from helpers import cli, employment_graph, fresh_graph, mcp_session, run, works_at

from selfgraph import ConflictError, EvidenceInput, ValidationError
from selfgraph.ids import decision_id, preference_id, relation_id


def test_rename_relation_type_keeps_versions_evidence_steps_and_retirements(capsys):
    g = employment_graph("rn", contradiction="supersede")
    first = run(g.relations.create("person:ann", "WORKS_AT", "company:acme", evidence=[EvidenceInput(source_id="s1")]))
    run(g.relations.update(first.id, set_properties={"role": "dev"}))
    run(g.relations.create("person:ann", "WORKS_AT", "company:globex"))
    run(g.decisions.create("Join", steps=[first.id]))
    plan = run(g.maintenance.rename_type("works at", "employed_by", kind="relation"))
    assert (plan.old, plan.new, plan.entities, plan.relations, plan.decisions) == ("WORKS_AT", "EMPLOYED_BY", 0, 2, 1)
    assert [w.code for w in plan.warnings] == ["unknown_relation_type"] and plan.conflicts == []
    assert run(g.maintenance.rename_type("WORKS_AT", "EMPLOYED_BY", kind="relation", dry_run=False)).relations == 2
    assert run(g.relations.get(first.id)) is None
    moved = relation_id("person:ann", "EMPLOYED_BY", "company:acme")
    versions = run(g.relations.versions(moved, newest_first=False))
    assert [(v.type, v.revision, v.properties) for v in versions] == [
        ("EMPLOYED_BY", 1, {}),
        ("EMPLOYED_BY", 2, {"role": "dev"}),
    ]
    assert versions[-1].invalidated_by == relation_id("person:ann", "EMPLOYED_BY", "company:globex")
    assert [e.source_id for e in run(g.relations.evidence(moved)).items] == ["s1"]
    assert [s.relation_id for s in run(g.decisions.list()).items[0].steps] == [moved]

    run(g.relations.create("person:ann", "LIKES", "company:acme"))
    run(g.relations.create("person:ann", "ENJOYS", "company:acme"))
    taken = relation_id("person:ann", "ENJOYS", "company:acme")
    assert cli(g, ["maintenance", "rename-type", "likes", "enjoys", "--relation"], capsys)["conflicts"] == [taken]
    with pytest.raises(ConflictError, match=taken):
        run(g.maintenance.rename_type("LIKES", "ENJOYS", kind="relation", dry_run=False))
    for kind, new in (("relation", "prefers"), ("edge", "X")):
        with pytest.raises(ValidationError):
            run(g.maintenance.rename_type("LIKES", new, kind=kind))
    with mcp_session("rn") as srv:
        run(srv.create_entity("Ann", "Person"))
        run(srv.create_relation("person:ann", "KNOWS", "person:ann"))
        assert run(srv.maintenance_rename_type("knows", "MET", kind="relation", dry_run=False))["relations"] == 1
        assert run(srv.get_relation(relation_id("person:ann", "MET", "person:ann")))["type"] == "MET"


def _staffed():
    g = employment_graph("rn", contradiction="supersede")
    run(g.entities.create("Initech", "Startup"))
    first = run(g.relations.create("person:ann", "WORKS_AT", "company:acme", evidence=[EvidenceInput(source_id="s1")]))
    run(g.relations.update(first.id, set_properties={"role": "dev"}))
    run(g.relations.create("person:ann", "WORKS_AT", "startup:initech"))
    run(g.relations.create("company:globex", "OWNS", "company:acme", id="relation:own"))
    run(g.preferences.create("person:ann", "employer", "company:globex", about_entity="company:acme"))
    run(
        g.decisions.create(
            "Join", steps=[first.id], actor_entity="company:acme", alternative_entities=["company:globex"]
        )
    )
    run(g.insert.facts({"relations": [works_at("hooli", person="bob")]}, placeholders=True))
    run(g.entities.create("Acme Corp", "Company", id="company:acme-corp"))
    run(g.entities.merge("company:acme", "company:acme-corp"))
    return g, first


def test_rename_type_moves_ids_history_and_references():
    g, first = _staffed()
    plan = run(g.maintenance.rename_type("company", "Employer"))
    assert (plan.dry_run, plan.entities, plan.relations, plan.preferences, plan.decisions) == (True, 3, 3, 1, 1)
    assert plan.conflicts == [] and [w.code for w in plan.warnings] == ["unknown_entity_type"]
    assert run(g.entities.get("company:acme")) is not None

    done = run(g.maintenance.rename_type("company", "Employer", dry_run=False))
    assert done.model_dump(exclude={"dry_run", "warnings"}) == plan.model_dump(exclude={"dry_run", "warnings"})
    assert run(g.entities.get("company:acme")) is None and run(g.relations.get(first.id)) is None
    acme = run(g.entities.get("employer:acme"))
    assert (acme.type, acme.name) == ("Employer", "Acme")
    assert run(g.entities.get("employer:hooli")).placeholder
    moved = relation_id("person:ann", "WORKS_AT", "employer:acme")
    versions = run(g.relations.versions(moved, newest_first=False))
    assert [(v.revision, v.properties) for v in versions] == [(1, {}), (2, {"role": "dev"})]
    assert versions[-1].invalidated_by == relation_id("person:ann", "WORKS_AT", "startup:initech")
    assert [e.source_id for e in run(g.relations.evidence(moved)).items] == ["s1"]
    own = run(g.relations.get("relation:own"))
    assert (own.from_entity, own.to_entity) == ("employer:globex", "employer:acme")
    [pref] = run(g.preferences.list("person:ann")).items
    assert pref.id == preference_id("person:ann", "preference", "employer", "employer:globex")
    assert (pref.value_entity, pref.about_entity) == ("employer:globex", "employer:acme")
    trace = run(g.decisions.get(decision_id("employer:acme", "Join")))
    assert [s.relation_id for s in trace.steps] == [moved]
    assert (trace.alternative_entities, trace.steps[0].to_entity) == (["employer:globex"], "employer:acme")
    assert [m.survivor_id for m in run(g.entities.merges("employer:acme")).items] == ["employer:acme"]
    assert run(g.maintenance.rename_type("company", "Employer", dry_run=False)).entities == 0


def test_rename_type_conflicts_schema_and_validation(capsys):
    g = fresh_graph("rn", schema={"entities": [{"name": "Person"}, {"name": "Firm", "aliases": ["Biz"]}]})
    run(g.entities.create("Acme", "Company"))
    run(g.entities.create("Acme", "Firm"))
    plan = run(g.maintenance.rename_type("Company", "biz"))
    assert (plan.new, plan.conflicts, plan.warnings) == ("Firm", ["firm:acme"], [])
    with pytest.raises(ConflictError, match="firm:acme"):
        run(g.maintenance.rename_type("Company", "Firm", dry_run=False))
    assert run(g.entities.get("company:acme")).type == "Company"
    with pytest.raises(ValidationError) as err:
        run(g.maintenance.rename_type("Company", "Relation"))
    assert "reserved" in str(err.value)
    strict = fresh_graph("rn", schema={"entities": [{"name": "Person"}]}, schema_mode="strict")
    with pytest.raises(ValidationError) as err:
        run(strict.maintenance.rename_type("person", "Human"))
    assert err.value.code == "schema_violation"

    plain = fresh_graph("rn")
    run(plain.entities.create("Ann", "person"))
    out = cli(plain, ["maintenance", "rename-type", "person", "Person", "--apply"], capsys)
    assert (out["entities"], out["relations"], out["dry_run"]) == (1, 0, False)
    assert run(plain.entities.get("person:ann")).type == "Person"
    with mcp_session("rn") as srv:
        run(srv.create_entity("Ann", "Person"))
        assert run(srv.maintenance_rename_type("Person", "User"))["entities"] == 1
        assert run(srv.maintenance_rename_type("Person", "User", dry_run=False))["dry_run"] is False
        assert run(srv.get_entity("user:ann"))["type"] == "User"
