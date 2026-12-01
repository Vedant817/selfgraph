import asyncio
import importlib
import json
from pathlib import Path

import pytest

pytest.importorskip("kuzu")
pytest.importorskip("mcp")

import selfgraph.mcp.server as srv  # noqa: E402

BENCH = Path(__file__).resolve().parents[1] / "benchmarks" / "agent"
GRAPH_LOOKUPS = {
    "Which team owns Ledgerline?": ("OWNS", "system:ledgerline"),
    "Who leads the Infrastructure team?": ("LEADS", "team:infrastructure"),
}
SEARCHES = {"Which team owns Ledgerline?": "Ledgerline", "Who leads the Infrastructure team?": "Infrastructure"}


def _bench(monkeypatch, name):
    monkeypatch.syspath_prepend(str(BENCH))
    monkeypatch.setattr(srv, "_settings", srv._settings)
    return importlib.import_module(name)


def test_agent_benchmark_dataset_is_consistent(monkeypatch):
    documents = _bench(monkeypatch, "harness").load_documents()
    questions = json.loads((BENCH / "data" / "questions.json").read_text(encoding="utf-8"))
    facts = json.loads((BENCH / "data" / "facts.json").read_text(encoding="utf-8"))
    corpus = " ".join(d.text for d in documents).lower()
    kinds = {"lookup", "multi_hop", "connection", "impact", "temporal", "aggregation", "unanswerable"}

    assert len(documents) == 31 and all(d.date and d.title for d in documents)
    assert len(questions) == 38 and len({q["id"] for q in questions}) == len(questions)
    assert {q["kind"] for q in questions} == kinds and all(q["question"] and q["answer"] for q in questions)
    assert all(e["name"].lower() in corpus for e in facts["entities"])
    assert all(a.lower() in corpus for e in facts["entities"] for a in e.get("aliases", []))
    dates = {d.id: d.date for d in documents}
    assert all(r["event_time"] >= dates[r["evidence"][0]["source_id"]] for r in facts["relations"])


class ScriptedModel:
    def __init__(self, harness):
        """A chat client that plays a fixed tool-calling script per condition and grades by containment.

        @param harness (Any): the benchmark harness module, for its Reply and ToolCall types.
        """
        self.h = harness
        self.offered = {}

    def _reply(self, content=None, call=None, step=0, tokens=(100, 10)):
        calls = [self.h.ToolCall(f"call-{step}", call[0], json.dumps(call[1]))] if call else []
        return self.h.Reply(content, calls, input_tokens=tokens[0], output_tokens=tokens[1])

    def _grade(self, messages):
        text = messages[1]["content"]
        gold = text.split("Gold answer: ", 1)[1].split("\n", 1)[0]
        answer = text.split("Answer to grade: ", 1)[1]
        verdict = "correct" if answer.lower() in gold.lower() else "wrong"
        return self._reply('Grade:\n{"verdict": "' + verdict + '", "reason": "compared"}', tokens=(50, 5))

    async def complete(self, model, messages, tools):
        if model == "fake/judge":
            return self._grade(messages)
        names = [t["function"]["name"] for t in tools]
        condition = "graph" if "retrieve" in names else "baseline"
        self.offered[condition] = names
        question = messages[1]["content"]
        results = [m["content"] for m in messages if m["role"] == "tool"]
        step = len(results)
        if condition == "baseline":
            if step == 0:
                return self._reply(call=("search_documents", {"pattern": SEARCHES[question]}), step=step)
            if step == 1:
                first = json.loads(results[0])["hits"][0]["id"]
                return self._reply(call=("read_document", {"id": first}), step=step)
            return self._reply("I could not find it in the documents.")
        rel_type, target = GRAPH_LOOKUPS[question]
        if step == 0:
            return self._reply(call=("get_entity", {"id": "nope"}), step=step)
        if step == 1:
            return self._reply(call=("check_answerable", {"question": question}), step=step)
        if step == 2:
            return self._reply(call=("list_relations", {"type": rel_type, "to_entity": target}), step=step)
        if step == 3:
            source = json.loads(results[2])["items"][0]["from_entity"]
            return self._reply(call=("get_entity", {"id": source}), step=step)
        return self._reply(json.loads(results[3])["name"])


def test_agent_benchmark_offers_only_read_only_server_tools(monkeypatch):
    harness = _bench(monkeypatch, "harness")
    listed = asyncio.run(srv.build_server().list_tools())
    read_only = {t.name for t in listed if t.annotations and t.annotations.read_only_hint}

    tools = asyncio.run(harness.GraphTools.open()).names

    assert set(tools) == read_only - harness.STATEFUL_TOOLS
    assert {"retrieve", "neighbors", "find_path", "find_entities", "graph_diff", "run_cypher"} <= set(tools)
    assert not {"insert_facts", "insert_text", "delete_entity", "maintenance_prune", "certify_relation"} & set(tools)
    monkeypatch.setattr(harness, "STATEFUL_TOOLS", frozenset({"neighbors"}))
    assert "neighbors" not in asyncio.run(harness.GraphTools.open()).names


def test_agent_benchmark_estimate_stops_before_any_model_call(tmp_path, monkeypatch, capsys):
    bench = _bench(monkeypatch, "run")

    class NoCalls:
        async def complete(self, model, messages, tools):
            raise AssertionError("the estimate must not call a model")

    argv = ["--model", "fake/agent", "--price", "1,10", "--estimate", "--results", str(tmp_path)]

    assert bench.main(argv, client=NoCalls()) == 0
    out = capsys.readouterr().out
    assert "| baseline |" in out and "| graph |" in out and "| judge |" in out
    assert "Estimated total:" in out and "for the priced rows" not in out
    assert not list(tmp_path.iterdir())


def test_agent_benchmark_runs_both_conditions_and_reports(tmp_path, monkeypatch, capsys):
    bench = _bench(monkeypatch, "run")
    model = ScriptedModel(importlib.import_module("harness"))
    argv = ["--model", "fake/agent", "--judge", "fake/judge", "--questions", "2", "--results", str(tmp_path)]
    argv += ["--price", "1,10", "--judge-price", "2,20"]

    assert bench.main(argv, client=model) == 0

    [path] = tmp_path.glob("*.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    facts = json.loads((BENCH / "data" / "facts.json").read_text(encoding="utf-8"))
    assert result["graph"]["counts"]["entities"] == len(facts["entities"])
    tools = result["graph"]["tools"]
    documents = ["list_documents", "read_document", "search_documents"]
    assert model.offered == {"baseline": documents, "graph": documents + tools}

    graph_runs = [r for r in result["runs"] if r["condition"] == "graph"]
    assert [r["answer"] for r in graph_runs] == ["Payments", "Ines Duarte"]
    calls = graph_runs[0]["tool_calls"]
    assert [c["name"] for c in calls] == ["get_entity", "check_answerable", "list_relations", "get_entity"]
    assert [c["ok"] for c in calls] == [False, True, True, True]
    assert json.loads(calls[0]["error"])["code"] == "invalid_argument"
    baseline_runs = [r for r in result["runs"] if r["condition"] == "baseline"]
    assert [c["name"] for c in baseline_runs[0]["tool_calls"]] == ["search_documents", "read_document"]

    graph, baseline = result["summary"]["graph"], result["summary"]["baseline"]
    assert (graph["correct"], graph["accuracy"], baseline["wrong"], baseline["accuracy"]) == (2, 1.0, 2, 0.0)
    tokens = ("input_tokens", "output_tokens", "tool_calls", "tool_errors")
    assert [graph[k] for k in tokens] == [1000, 100, 8, 2]
    assert [baseline[k] for k in tokens] == [600, 60, 4, 0]
    assert graph["cost"] == pytest.approx(0.002) and graph["cost_complete"] is True
    assert baseline["cost"] == pytest.approx(0.0012) and graph["judge_cost"] == pytest.approx(0.0004)
    assert graph["failures"] == baseline["failures"] == 0 and graph["p95_seconds"] > 0

    out = capsys.readouterr().out
    assert out.index("| Estimate |") < out.index("| Condition |")
    assert "| graph | 2 | 1.00 | 2 | 0 | 0 | 0 |" in out and "| 1000 | 100 | 0.0020 | 8 | 2 | 0 |" in out
    assert "Judge: 200 input tokens, 20 output tokens, 0.0008 USD." in out
    assert f"{len(facts['entities'])} entities" in out and f"{len(tools)} read-only tools" in out
    assert f"results: {path}" in out
